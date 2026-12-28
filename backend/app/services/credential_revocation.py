"""Everything that can act as a person besides their sessions, and ending all of it at once.

Signing out ends sessions. What a person set up to act for them outlives that: API
keys they issued, applications they connected over OAuth, chat accounts linked to
them, the signing secrets of routines and workflow webhooks that run as them, and
the event sources they own, whose credentials they chose. Whoever held one of their
sessions could have set any of these up. The separate, explicitly requested
revocation ends them together in every organization the person belongs to.
Changing or resetting the password preserves them and only ends sessions, unless
the person asks for both at once; when it preserves them, the console shows them
what is left (`users.credential_review_at`) until they revoke it or dismiss that.

The platform's own short-lived run keys are left alone: nobody holds them, and a
run in flight would fail for nothing.
"""

import logging
from collections import Counter
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.exceptions import AppException
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.workflow_exposure import WorkflowExposure
from app.repositories import (
    agent_trigger_repo,
    api_key_repo,
    channel_identity_repo,
    discord_role_mapping_repo,
    oauth_repo,
    user_repo,
)
from app.repositories import event_source as event_source_repo
from app.repositories import workflow_exposure as workflow_exposure_repo
from app.schemas.credential_revocation import (
    ActingCredential,
    ActingCredentialList,
    CredentialsRevoked,
    RevocationReason,
)
from app.services.agent_trigger import AgentTriggerService
from app.services.authz import PrincipalService
from app.services.channel_link import ChannelLinkService
from app.services.oauth_server import client_name
from app.services.security_notice import queue_security_notice
from app.services.workflow_exposure import WorkflowExposureService

logger = logging.getLogger(__name__)


class CredentialRevocationService:
    """List and revoke what acts as one person, across their organizations."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def list_for(self, user_id: UUID) -> ActingCredentialList:
        """What would stop working if the person revoked everything now."""
        now = datetime.now(UTC)
        items: list[ActingCredential] = [
            ActingCredential(
                kind="api_key",
                id=key.id,
                name=key.name,
                detail=key.prefix,
                organization_id=key.organization_id,
                organization_name=organization,
                created_at=key.created_at,
                last_used_at=key.last_used_at,
            )
            for key, organization in await api_key_repo.list_live_issued_by(
                self.db, user_id=user_id, now=now
            )
        ]
        items += [
            ActingCredential(
                kind="connected_app",
                id=grant.id,
                name=client_name(client),
                organization_id=grant.organization_id,
                organization_name=organization,
                created_at=grant.created_at,
            )
            for grant, client, organization in await oauth_repo.list_live_grants_of(
                self.db, user_id=user_id
            )
        ]
        items += [
            ActingCredential(
                kind="chat_account",
                id=identity.id,
                name=identity.platform_username
                or identity.platform_display_name
                or identity.platform_user_id,
                detail=identity.platform,
                created_at=identity.created_at,
            )
            for identity in await channel_identity_repo.list_for_user(self.db, user_id=user_id)
        ]
        items += [
            ActingCredential(
                kind="routine_secret",
                id=trigger.id,
                name=trigger.name or agent,
                detail=agent,
                organization_id=trigger.organization_id,
                organization_name=organization,
                created_at=trigger.created_at,
                last_used_at=trigger.last_fired_at,
            )
            for trigger, agent, organization in await agent_trigger_repo.list_signed_acting_as(
                self.db, user_id=user_id
            )
        ]
        items += [
            ActingCredential(
                kind="workflow_secret",
                id=exposure.id,
                name=workflow,
                detail=exposure.adapter,
                organization_id=exposure.organization_id,
                organization_name=organization,
                created_at=exposure.created_at,
            )
            for exposure, workflow, organization in await workflow_exposure_repo.list_signed_run_as(
                self.db, user_id=user_id
            )
        ]
        items += [
            ActingCredential(
                kind="event_source",
                id=source.id,
                name=source.name,
                detail=source.provider,
                organization_id=source.organization_id,
                organization_name=organization,
                created_at=source.created_at,
            )
            for source, organization in await event_source_repo.list_active_owned_by(
                self.db, user_id=user_id
            )
        ]
        items += [
            ActingCredential(
                kind="source_subscription",
                id=trigger.id,
                name=trigger.name or agent,
                detail=source,
                organization_id=trigger.organization_id,
                organization_name=organization,
                created_at=trigger.created_at,
                last_used_at=trigger.last_fired_at,
            )
            for trigger, agent, source, organization in await event_source_repo.routines_fed_by_others(
                self.db, user_id=user_id
            )
        ]
        items += [
            ActingCredential(
                kind="source_subscription",
                id=exposure.id,
                name=workflow,
                detail=source,
                organization_id=exposure.organization_id,
                organization_name=organization,
                created_at=exposure.created_at,
            )
            for exposure, workflow, source, organization in (
                await event_source_repo.workflows_fed_by_others(self.db, user_id=user_id)
            )
        ]
        return ActingCredentialList(items=items, total=len(items))

    async def revoke_all(
        self, user_id: UUID, *, reason: RevocationReason, actor_user_id: UUID | None
    ) -> CredentialsRevoked:
        """Revoke every key and application grant, disconnect every chat account and
        replace every routine signing secret the person has, in every organization.

        A routine's new secret is shown to nobody: an application that registered
        the hook itself is told it, and the person rotates once more to read one
        for a hook they set up by hand. A routine whose secret cannot be replaced -
        its creator can no longer run its agent - is paused instead; both count
        as `routine_secrets`. A workflow webhook that runs as the person is treated
        the same way. An event source the person owns stops admitting deliveries,
        so nothing it feeds runs until they replace its credentials and resume it.
        A routine or workflow of theirs fed by a source somebody else owns is
        paused, and the source left as it is: its secret is not theirs to replace.

        Each organization whose keys, applications or routines were touched is
        told so in its audit trail, and the whole is recorded against the person.
        These are aggregate `user.credentials_revoked` entries after all changes;
        nested rotations, unlinks and Discord reconciliation emit no individual
        audit entries in this batch. Manual operations keep their normal audit.
        """
        # A credential minted under a recent sign-in holds a share of this row until
        # it commits (`require_recent_sign_in`), so it is revoked here or refused there.
        person = await user_repo.get_by_id_for_no_key_update(self.db, user_id)
        if person is not None and person.credential_review_at is not None:
            await user_repo.update(
                self.db, db_user=person, update_data={"credential_review_at": None}
            )
        routines = await agent_trigger_repo.list_signed_acting_as(
            self.db, user_id=user_id, for_update=True
        )
        exposures = await workflow_exposure_repo.list_signed_run_as(
            self.db, user_id=user_id, for_update=True
        )
        at = datetime.now(UTC)
        grant_orgs = await oauth_repo.revoke_grants_of(self.db, user_id=user_id, at=at)
        keys = await api_key_repo.revoke_issued_by(self.db, user_id=user_id, at=at)
        key_orgs = [organization_id for organization_id, grant in keys if grant is None]

        chat = ChannelLinkService(self.db)
        identities = await chat.linked(user_id)
        discord_orgs = (
            sorted(
                {
                    organization_id
                    for organization_id, _ in await discord_role_mapping_repo.synced_people(
                        self.db, user_id=user_id
                    )
                }
            )
            if any(identity.platform == "discord" for identity in identities)
            else []
        )
        unlinked = 0
        discord_unlinked = 0
        for identity in identities:
            removed = await chat.unlink(user_id, identity.id, audit_changes=False)
            unlinked += removed
            if removed and identity.platform == "discord":
                discord_unlinked += 1

        subscription_orgs: list[UUID] = []
        for trigger, *_names in await event_source_repo.routines_fed_by_others(
            self.db, user_id=user_id
        ):
            await agent_trigger_repo.update(
                self.db, trigger=trigger, update_data={"is_active": False}
            )
            subscription_orgs.append(trigger.organization_id)
        for exposure, *_names in await event_source_repo.workflows_fed_by_others(
            self.db, user_id=user_id
        ):
            await workflow_exposure_repo.update(
                self.db, exposure=exposure, update_data={"is_active": False}
            )
            subscription_orgs.append(exposure.organization_id)
        source_orgs = await event_source_repo.deactivate_owned_by(self.db, user_id=user_id)
        # Nested operations leave the batch's audit to the aggregate below, so
        # no chain lock is held while another credential still needs changing.
        routine_orgs: list[UUID] = []
        for trigger, _agent, _organization in routines:
            await self._replace_secret(trigger, user_id)
            routine_orgs.append(trigger.organization_id)
        workflow_orgs: list[UUID] = []
        for exposure, _workflow, _organization in exposures:
            await self._replace_workflow_secret(exposure, user_id)
            workflow_orgs.append(exposure.organization_id)

        revoked = CredentialsRevoked(
            api_keys=len(key_orgs),
            connected_apps=len(grant_orgs),
            chat_accounts=unlinked,
            routine_secrets=len(routine_orgs),
            workflow_secrets=len(workflow_orgs),
            event_sources=len(source_orgs),
            source_subscriptions=len(subscription_orgs),
        )
        by_org: dict[UUID, Counter[str]] = {}
        for kind, organizations in (
            ("api_keys", key_orgs),
            ("connected_apps", grant_orgs),
            ("routine_secrets", routine_orgs),
            ("workflow_secrets", workflow_orgs),
            ("event_sources", source_orgs),
            ("source_subscriptions", subscription_orgs),
        ):
            for organization_id in organizations:
                by_org.setdefault(organization_id, Counter())[kind] += 1
        for organization_id in discord_orgs if discord_unlinked else []:
            by_org.setdefault(organization_id, Counter())["chat_accounts"] += discord_unlinked
        # All mutations precede any audit lock. Overlapping explicit revocations
        # then take organization chains in the same order, deployment last.
        for organization_id in sorted(by_org):
            counts = by_org[organization_id]
            await record_audit(
                self.db,
                actor_user_id=actor_user_id,
                organization_id=organization_id,
                action="user.credentials_revoked",
                target_type="user",
                target_id=str(user_id),
                details={"reason": reason, **counts},
            )
        await record_audit(
            self.db,
            actor_user_id=actor_user_id,
            action="user.credentials_revoked",
            target_type="user",
            target_id=str(user_id),
            details={"reason": reason, **revoked.model_dump()},
        )
        if reason == "requested":
            await queue_security_notice(self.db, user_id=user_id, event="credentials_revoked")
        return revoked

    async def dismiss_review(self, user_id: UUID) -> None:
        """Stop showing what a password change left acting as the person; it stays."""
        person = await user_repo.get_by_id(self.db, user_id)
        if person is not None and person.credential_review_at is not None:
            await user_repo.update(
                self.db, db_user=person, update_data={"credential_review_at": None}
            )

    async def _replace_secret(self, trigger: AgentTrigger, creator: UUID) -> None:
        """Replace one routine's signing secret as its creator, or pause it if that fails."""
        ctx = await PrincipalService(self.db).for_member(
            organization_id=trigger.organization_id, user_id=creator
        )
        if ctx is not None:
            try:
                await AgentTriggerService(self.db).rotate_secret(
                    ctx, trigger.agent_id, trigger.id, audit_changes=False
                )
            except AppException:
                logger.warning("routine_secret_not_replaced", extra={"trigger_id": str(trigger.id)})
            else:
                return
        await agent_trigger_repo.update(self.db, trigger=trigger, update_data={"is_active": False})

    async def _replace_workflow_secret(self, exposure: WorkflowExposure, principal: UUID) -> None:
        """Replace one workflow webhook's signing secret as the person it runs as, or
        pause it if that fails."""
        ctx = await PrincipalService(self.db).for_member(
            organization_id=exposure.organization_id, user_id=principal
        )
        if ctx is not None:
            try:
                await WorkflowExposureService(self.db).rotate_secret(
                    ctx, exposure.workflow_id, exposure.id, audit_changes=False
                )
            except AppException:
                logger.warning(
                    "workflow_secret_not_replaced", extra={"exposure_id": str(exposure.id)}
                )
            else:
                return
        await workflow_exposure_repo.update(
            self.db, exposure=exposure, update_data={"is_active": False}
        )
