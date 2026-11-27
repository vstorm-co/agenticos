"""Everything that can act as a person besides their sessions, and ending all of it at once.

Signing out ends sessions. What a person set up to act for them outlives that: API
keys they issued, applications they connected over OAuth, chat accounts linked to
them, and the signing secrets of routines that run as them. Whoever held one of
their sessions could have set any of these up, so the recovery actions - changing
or resetting the password, or asking for it outright - end them together, in every
organization the person belongs to.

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
from app.repositories import agent_trigger_repo, api_key_repo, channel_identity_repo, oauth_repo
from app.schemas.credential_revocation import (
    ActingCredential,
    ActingCredentialList,
    CredentialsRevoked,
    RevocationReason,
)
from app.services.access import member_context
from app.services.agent_trigger import AgentTriggerService
from app.services.channel_link import ChannelLinkService
from app.services.oauth_server import client_name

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
        as `routine_secrets`.

        Each organization whose keys, applications or routines were touched is
        told so in its audit trail, and the whole is recorded against the person.
        """
        at = datetime.now(UTC)
        grant_orgs = await oauth_repo.revoke_grants_of(self.db, user_id=user_id, at=at)
        keys = await api_key_repo.revoke_issued_by(self.db, user_id=user_id, at=at)
        key_orgs = [organization_id for organization_id, grant in keys if grant is None]

        chat = ChannelLinkService(self.db)
        unlinked = 0
        for identity in await chat.linked(user_id):
            unlinked += await chat.unlink(user_id, identity.id)

        routine_orgs: list[UUID] = []
        for trigger, _agent, _organization in await agent_trigger_repo.list_signed_acting_as(
            self.db, user_id=user_id
        ):
            await self._replace_secret(trigger, user_id)
            routine_orgs.append(trigger.organization_id)

        revoked = CredentialsRevoked(
            api_keys=len(key_orgs),
            connected_apps=len(grant_orgs),
            chat_accounts=unlinked,
            routine_secrets=len(routine_orgs),
        )
        by_org: dict[UUID, Counter[str]] = {}
        for kind, organizations in (
            ("api_keys", key_orgs),
            ("connected_apps", grant_orgs),
            ("routine_secrets", routine_orgs),
        ):
            for organization_id in organizations:
                by_org.setdefault(organization_id, Counter())[kind] += 1
        for organization_id, counts in by_org.items():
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
        return revoked

    async def _replace_secret(self, trigger: AgentTrigger, creator: UUID) -> None:
        """Replace one routine's signing secret as its creator, or pause it if that fails."""
        ctx = await member_context(
            self.db, organization_id=trigger.organization_id, user_id=creator
        )
        if ctx is not None:
            try:
                await AgentTriggerService(self.db).rotate_secret(ctx, trigger.agent_id, trigger.id)
            except AppException:
                logger.warning("routine_secret_not_replaced", extra={"trigger_id": str(trigger.id)})
            else:
                return
        await agent_trigger_repo.update(self.db, trigger=trigger, update_data={"is_active": False})
