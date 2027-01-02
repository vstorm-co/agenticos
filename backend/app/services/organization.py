import contextlib
import logging
from dataclasses import replace
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import current_impersonator, record_audit
from app.core.chat_costs import chat_cost_policy
from app.core.config import settings
from app.core.currency import ReportingQuote
from app.core.exceptions import (
    AlreadyExistsError,
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    ConflictError,
    NotFoundError,
)
from app.core.field_errors import refused_field
from app.core.permissions import Perm
from app.db.locks import LOCK_NOT_AVAILABLE, LockScope, hold_name, hold_subject, try_hold_name
from app.db.models.agent import AgentKind, AgentStatus
from app.db.models.knowledge_base import KnowledgeBase
from app.db.models.organization import Organization, OrganizationMember, OrgRole
from app.db.models.resource_grant import Visibility
from app.db.models.service_connection import ServiceConnection, ServiceConnectionKind
from app.repositories import (
    agent_repo,
    agent_run_repo,
    credential_repo,
    invitation_repo,
    knowledge_base_repo,
    member_repo,
    organization_repo,
    service_connection_repo,
)
from app.repositories.monetary import set_terms as set_monetary_terms
from app.schemas.console_experience import ChatHomeOverrides, OnboardingReminderOverrides
from app.schemas.console_presentation import ConsoleNotices, stored_role_defaults
from app.schemas.currency import CurrencyContext
from app.schemas.onboarding import MemberSetupPolicy
from app.schemas.organization import (
    OrganizationCreate,
    OrganizationList,
    OrganizationRead,
    OrganizationUpdate,
)
from app.services import skill_library, speech_to_text
from app.services.attachment_reading import reader_kind
from app.services.authz import PrincipalService
from app.services.authz.types import Principal
from app.services.currency import CurrencyService
from app.services.deployment_settings import DeploymentSettingsService
from app.services.file_storage import avatar_filename, get_file_storage
from app.services.ingestion_config import IngestionConfigService
from app.services.invitation_admission import admits
from app.services.mfa import require_policy_editor, require_policy_session
from app.services.model_outputs import model_outputs, not_chat_refusal
from app.services.model_profile import choosable_for_others
from app.services.monetary import MonetaryService
from app.services.proactive import ProactiveService
from app.services.room import RoomService
from app.services.signup_policy import admitted_by_policy
from app.services.skills import SkillService
from app.services.speech_to_text_settings import SpeechToTextSettingsService
from app.services.text_to_speech_settings import TextToSpeechSettingsService
from app.worker.jobs import Restamp

if TYPE_CHECKING:
    from app.services.rag.vectorstore import BaseVectorStore

logger = logging.getLogger(__name__)

# The platform's own initiative: spending, so gated like a budget (#2301).
_PROACTIVE_FIELDS = frozenset(
    {
        "proactive_enabled",
        "proactive_model_profile_id",
        "proactive_days",
        "proactive_hour",
        "proactive_timing",
        "proactive_watches_enabled",
        "proactive_watch_min_minutes",
    }
)
_WELCOME_FIELDS = frozenset({"welcome_dm_enabled", "welcome_dm_text"})

_SPEECH_FIELDS = frozenset(
    {
        "speech_to_text_provider",
        "speech_to_text_model",
        "speech_to_text_secret_id",
        "speech_to_text_service_id",
        "speech_to_text_language",
        "dictation_max_seconds",
    }
)
"""The organization's speech-to-text default (#1797), validated together when any is named."""


def _org_read(
    org: Organization, member_count: int, role: str, *, is_default: bool = False
) -> OrganizationRead:
    """One organization as a member of it sees it.

    `member_count` and `role` are not on the row - the first is a count over
    the membership table, the second is the caller's own membership - so every
    response has to carry them in alongside it. `is_default` is the deployment's
    setting, which is not on the row either.
    """
    return OrganizationRead(
        id=org.id,
        onboarding_reminders=OnboardingReminderOverrides.model_validate(org.onboarding_reminders)
        if org.onboarding_reminders is not None
        else None,
        member_setup=MemberSetupPolicy.model_validate(org.member_setup)
        if org.member_setup is not None
        else None,
        console_role_defaults=stored_role_defaults(org.console_role_defaults),
        console_notices=ConsoleNotices.model_validate(org.console_notices or {}),
        chat_cost_visibility=chat_cost_policy(org.chat_cost_visibility),
        attachment_reader=reader_kind(org.attachment_reader),
        attachment_reader_connection_id=org.attachment_reader_connection_id,
        chat_home_defaults=ChatHomeOverrides.model_validate(org.chat_home_defaults)
        if org.chat_home_defaults is not None
        else None,
        name=org.name,
        slug=org.slug,
        is_personal=org.is_personal,
        require_mfa=org.require_mfa is True,
        is_default=is_default,
        avatar_url=org.avatar_url,
        avatar_color=org.avatar_color,
        member_count=member_count,
        role=role,
        monthly_budget_usd=org.monthly_budget_usd,
        monetary_terms=org.monetary_terms or {},
        currency=org.currency,
        proactive_limit_usd=org.proactive_limit_usd,
        proactive_enabled=org.proactive_enabled,
        proactive_model_profile_id=org.proactive_model_profile_id,
        proactive_days=org.proactive_days,
        proactive_hour=org.proactive_hour,
        proactive_timing=org.proactive_timing,
        proactive_watches_enabled=org.proactive_watches_enabled,
        proactive_watch_min_minutes=org.proactive_watch_min_minutes,
        welcome_dm_enabled=org.welcome_dm_enabled,
        welcome_dm_text=org.welcome_dm_text,
        chat_may_waive_approvals=org.chat_may_waive_approvals,
        routines_may_trust_agent=org.routines_may_trust_agent,
        members_approve_own_accounts=org.members_approve_own_accounts,
        public_agenticos_attribution=org.public_agenticos_attribution,
        public_live_data=org.public_live_data,
        rooms_enabled=org.rooms_enabled,
        text_to_speech=org.text_to_speech,
        speech_to_text_provider=org.speech_to_text_provider,
        speech_to_text_model=org.speech_to_text_model,
        speech_to_text_secret_id=org.speech_to_text_secret_id,
        speech_to_text_service_id=org.speech_to_text_service_id,
        speech_to_text_language=org.speech_to_text_language,
        dictation_max_seconds=org.dictation_max_seconds,
        max_agents_per_chat=org.max_agents_per_chat,
        created_at=org.created_at,
        updated_at=org.updated_at,
    )


class OrganizationService:
    _ALLOWED_AVATAR_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}

    def __init__(self, db: AsyncSession, vector_store: BaseVectorStore | None = None):
        self.db = db
        # Present only on the teardown path, where the request built a store to
        # drop the tenant's vector tables with; None everywhere else, so ordinary
        # org operations do not pay for one they never use (#9).
        self._vector_store = vector_store

    async def currency_context(self, org_id: UUID, requester_id: UUID) -> CurrencyContext:
        await self.get_for_user(org_id, requester_id)
        return await CurrencyService(self.db).context(org_id)

    async def get_by_id(self, org_id: UUID) -> Organization:
        org = await organization_repo.get_by_id(self.db, org_id)
        if not org:
            raise NotFoundError(message="Organization not found", details={"org_id": str(org_id)})
        return org

    async def get_for_user(
        self, org_id: UUID, user_id: UUID
    ) -> tuple[Organization, OrganizationMember]:
        """Get org and verify current user is a member. Returns (org, membership)."""
        membership = await member_repo.get(self.db, organization_id=org_id, user_id=user_id)
        if not membership:
            raise NotFoundError(message="Organization not found", details={"org_id": str(org_id)})
        org = await organization_repo.get_by_id(self.db, org_id)
        if not org:
            raise NotFoundError(message="Organization not found", details={"org_id": str(org_id)})
        return org, membership

    async def read_for_user(self, org_id: UUID, user_id: UUID) -> OrganizationRead:
        """One organization, shaped for the member asking for it.

        Every route answering with a single organization ends here, including
        the ones that just changed it: a PATCH answers with the row as it now
        stands, and its member count and the caller's role are part of that.
        Two of them used to reach that by listing *every* organization the
        caller belongs to and scanning for the one they already held - a query
        per organization, to re-find one row.
        """
        org, membership = await self.get_for_user(org_id, user_id)
        count = await organization_repo.count_members(self.db, org_id)
        default_id = await self._default_organization_id()
        return _org_read(
            org, member_count=count, role=membership.role, is_default=org.id == default_id
        )

    async def list_readable_for_user(self, user_id: UUID) -> OrganizationList:
        """Every organization the caller belongs to, each with role and size."""
        rows = await self.list_for_user(user_id)
        default_id = await self._default_organization_id()
        items = [
            _org_read(
                row["org"],
                row["member_count"],
                row["role"],
                is_default=row["org"].id == default_id,
            )
            for row in rows
        ]
        return OrganizationList(items=items, total=len(items))

    async def list_for_user(self, user_id: UUID) -> list[dict]:
        # Role and member count in two grouped queries, not two per organization:
        # the role rides the membership join the listing already makes, and the
        # counts come back keyed by organization (#953).
        pairs = await organization_repo.list_for_user(self.db, user_id)
        counts = await organization_repo.member_counts_for(self.db, [org.id for org, _ in pairs])
        return [
            {"org": org, "role": role, "member_count": counts.get(org.id, 0)} for org, role in pairs
        ]

    async def create(self, data: OrganizationCreate, owner_id: UUID) -> Organization:
        """Create a new team organization (non-personal).

        Raises:
            AlreadyExistsError: If the slug is taken.
            BadRequestError: If this account already owns as many organizations
                as the deployment allows. Null is no ceiling, which is what a
                deployment that has never set one has - see
                `DeploymentSettings.max_organizations_per_user`.
        """
        await self.refuse_past_the_ceiling(owner_id)
        slug = data.slug
        if slug:
            if await organization_repo.slug_exists(self.db, slug):
                raise AlreadyExistsError(
                    message=(
                        f"The slug '{slug}' is taken. It is this organization's address in URLs "
                        "and has to be unique across the platform - pick a different one, or "
                        "leave it blank and one will be derived from the name."
                    ),
                    details={"slug": slug},
                )
        else:
            slug = await organization_repo.generate_unique_slug(self.db, data.name)

        org = await organization_repo.create(
            self.db,
            name=data.name,
            slug=slug,
            created_by_user_id=owner_id,
            is_personal=False,
            monthly_budget_usd=settings.DEFAULT_ORG_MONTHLY_BUDGET_USD,
            reporting_quote=ReportingQuote.from_settings(
                await CurrencyService(self.db).settings()
            ).model_dump(mode="json"),
        )
        await member_repo.create(
            self.db,
            organization_id=org.id,
            user_id=owner_id,
            role=OrgRole.OWNER.value,
        )
        await RoomService(self.db).join_global(org.id)
        await self._seed_bundled_skills(org.id, owner_id)
        await self._seed_system_agents(org.id, owner_id)
        return org

    async def _seed_system_agents(self, organization_id: UUID, owner_id: UUID) -> None:
        # Imported locally: the system agents reach the agent registry, whose
        # browser capability imports this module back through the user service.
        from app.services.assistant import AssistantService
        from app.services.system_agents import SystemAgentService

        await SystemAgentService(self.db).seed(organization_id=organization_id, owner_id=owner_id)
        # Every organization opens with AgenticOS, rather than waiting for somebody
        # to open the console before it has it. The Architect is off by default.
        await AssistantService(self.db).seed(organization_id)

    async def _seed_bundled_skills(self, organization_id: UUID, owner_id: UUID) -> None:
        """Copy every bundled skill into a brand-new organization.

        Implicit rather than an Install click (#281): a spec binds a skill by
        row id, so a bundled skill has to be a row before the Builder can offer
        it - and gating that row behind a per-person Install button meant two
        lists on the skills page and a step with no decision in it. Seeded as
        the owner with organization visibility, the same shape `seed-skills`
        writes. They are ordinary rows from that moment: an organization that
        does not want one deletes it, and nothing puts it back.
        """
        service = SkillService(self.db)
        ctx = PrincipalService(self.db).for_provisioning_owner(
            organization_id=organization_id, owner_id=owner_id
        )
        for bundled in skill_library.library():
            try:
                await service.install_from_library(ctx, bundled.key)
            except AlreadyExistsError:
                # Two bundled folders declaring one name - nothing validates the
                # library's own uniqueness. Skipping the twin keeps a packaging
                # mistake from refusing every registration on the deployment;
                # the seed-skills command tolerates the same collision.
                logger.warning("Bundled skill %r shares a name with another; skipped", bundled.key)

    async def refuse_past_the_ceiling(self, owner_id: UUID, *, transfer: bool = False) -> None:
        """Refuse a transition that would put this account over the deployment's limit.

        Checked here rather than at the route, because the route is not the only
        way in - and the refusal names the ceiling, so the answer to "why can I
        not" is in the response rather than in an administrator's memory.

        **Every transition into ownership calls it, not only a create.**
        `MemberService.transfer_ownership` makes an existing member an owner, and a
        ceiling enforced on new rows alone is one an account at its limit walks past
        by being handed somebody else's organization.

        The personal organization sign-up creates counts, which is why the
        schema refuses a ceiling of zero: an account that cannot own its own
        personal organization is an account that cannot be created.

        The lock is what makes the count mean anything. Read and acted on without
        one, two requests both pass it and both write - the ceiling is exceeded
        deterministically by clicking twice - and no constraint can express "at most
        five rows like this". Taken only where a limit exists, so an uncapped
        deployment pays nothing for it, and released by the transaction either way.
        """
        limit = (await DeploymentSettingsService(self.db).limits()).organizations_per_user
        if limit is None:
            return
        await hold_subject(self.db, LockScope.ORGANIZATIONS_PER_USER, owner_id)
        owned = await organization_repo.count_owned_by(self.db, owner_id)
        if owned >= limit:
            raise BadRequestError(
                message=(
                    "The new owner already owns as many organizations as this deployment allows"
                    if transfer
                    else f"This deployment allows {limit} organizations per account, and you own "
                    f"{owned}. Ask an administrator to raise the limit, or leave one you no "
                    "longer need."
                ),
                # Only a caller checking their own limit may see the account-wide count.
                details={"limit": limit} if transfer else {"limit": limit, "owned": owned},
            )

    async def _default_organization_id(self) -> UUID | None:
        placement = await DeploymentSettingsService(self.db).new_account_placement()
        return placement.default_organization_id

    async def settle_new_account(
        self,
        user_id: UUID,
        email: str,
        *,
        invitation_token: str | None = None,
        admitted_by_policy: bool = True,
        address_proved: bool = True,
    ) -> bool:
        """Give an account created just now the organizations the deployment says it starts in.

        Its own, unless the deployment has turned personal organizations off, and
        the default organization when one is set (#2156). Both account-creation
        paths - the sign-up form and a first sign-in through a provider - end here,
        so neither can place a person somewhere the other would not.

        The default organization only for an account the deployment's own rule
        admitted. One admitted solely by another organization's invitation or
        directory mapping was vouched for by that organization's managers, and
        joining it to the default one would let them add people to an
        organization they cannot manage.

        An account the deployment holds back until its address is confirmed
        (`address_proved=False`) joins later, through `settle_proved_account`.

        Returns:
            Whether a default organization waits for the address to be shown.
        """
        placement = await DeploymentSettingsService(self.db).new_account_placement()
        if placement.personal:
            await self.create_personal_org(user_id, email)
        if placement.default_organization_id is None or not admitted_by_policy:
            return False
        if not address_proved:
            return True
        if await self._invitation_stands_in(
            email, placement.default_organization_id, invitation_token=invitation_token
        ):
            return False
        await self._join_default(
            user_id,
            email,
            placement.default_organization_id,
            role=placement.role,
            custom_role_id=placement.custom_role_id,
            invitation_token=invitation_token,
        )
        return False

    async def settle_proved_account(
        self, user_id: UUID, email: str, *, pending_invitation_id: UUID | None = None
    ) -> None:
        """Join the default organization an account waited for until its address was shown.

        The deployment's rule is read again rather than remembered: what it admits
        now decides, as it would for an account created now.
        """
        placement = await DeploymentSettingsService(self.db).new_account_placement()
        organization_id = placement.default_organization_id
        if (
            organization_id is None
            or not await admitted_by_policy(self.db, email=email)
            or await member_repo.get(self.db, organization_id=organization_id, user_id=user_id)
        ):
            return
        await self._join_default(
            user_id,
            email,
            organization_id,
            role=placement.role,
            custom_role_id=placement.custom_role_id,
            invitation_token=None,
            pending_invitation_id=pending_invitation_id,
        )

    async def _join_default(
        self,
        user_id: UUID,
        email: str,
        organization_id: UUID,
        *,
        role: str,
        custom_role_id: UUID | None = None,
        invitation_token: str | None,
        pending_invitation_id: UUID | None = None,
    ) -> None:
        """Join the default organization, unless an invitation to it is about to.

        An invitation names its own role, and accepting one into an organization
        the person already joined is refused as "already a member" - so a
        newcomer invited as an admin would end up a member, with an invitation
        that no longer works. The invitation wins: the person joins when they
        accept it.
        """
        if await self._invitation_stands_in(
            email,
            organization_id,
            invitation_token=invitation_token,
            pending_invitation_id=pending_invitation_id,
        ):
            return
        await member_repo.create(
            self.db,
            organization_id=organization_id,
            user_id=user_id,
            role=role,
            custom_role_id=custom_role_id,
        )
        await RoomService(self.db).join_global(organization_id, user_id)
        await ProactiveService(self.db).queue_welcome(organization_id, user_id)

    async def _invitation_stands_in(
        self,
        email: str,
        organization_id: UUID,
        *,
        invitation_token: str | None,
        pending_invitation_id: UUID | None = None,
    ) -> bool:
        """Whether an invitation the person can still accept will join them instead."""
        invitations = [
            # This ID only defers default placement. Acceptance rechecks and
            # locks the invitation before granting anything. Taking its lock
            # under the user's proof lock would invert invitation deletion's FK.
            await invitation_repo.get_by_id(self.db, pending_invitation_id, fresh=True)
            if pending_invitation_id is not None
            else None,
            await invitation_repo.get_by_token(self.db, invitation_token)
            if invitation_token is not None
            else None,
            await invitation_repo.get_pending_for_org_email(
                self.db, organization_id=organization_id, email=email
            ),
        ]
        # Only an invitation the person can still accept stands in for the join:
        # one past its expiry, used up or revoked would leave them in nothing.
        return any(
            invitation is not None
            and invitation.organization_id == organization_id
            and admits(invitation, email=email)
            for invitation in invitations
        )

    async def fallback_for(self, user_id: UUID) -> Organization | None:
        """The organization a session acts in when the request names none.

        The default organization when the person belongs to it, then their
        personal one, then their only organization. `None` when that still leaves
        a choice - two organizations and neither of them default or personal -
        because guessing would be a request quietly acting in a tenant its
        sender never meant (#2156).
        """
        default_id = await self._default_organization_id()
        if default_id is not None and await member_repo.get(
            self.db, organization_id=default_id, user_id=user_id
        ):
            return await organization_repo.get_by_id(self.db, default_id)
        personal = await organization_repo.get_personal_for_user(self.db, user_id)
        if personal is not None:
            return personal
        memberships = await organization_repo.list_for_user(self.db, user_id)
        if len(memberships) == 1:
            return memberships[0][0]
        return None

    async def create_personal_org(self, user_id: UUID, email: str) -> Organization:
        """Create the Personal Organization for a newly registered user.

        It starts with the deployment's default monthly budget
        (`DEFAULT_ORG_MONTHLY_BUDGET_USD`, $100 unless configured otherwise), so
        a fresh account is not one runaway agent away from a surprise bill. A
        deployment that would rather start uncapped sets that to nothing.
        """
        slug = await organization_repo.generate_unique_slug(self.db, email.split("@")[0])
        org = await organization_repo.create(
            self.db,
            name="Personal",
            slug=slug,
            created_by_user_id=user_id,
            is_personal=True,
            monthly_budget_usd=settings.DEFAULT_ORG_MONTHLY_BUDGET_USD,
            reporting_quote=ReportingQuote.from_settings(
                await CurrencyService(self.db).settings()
            ).model_dump(mode="json"),
        )
        await member_repo.create(
            self.db,
            organization_id=org.id,
            user_id=user_id,
            role=OrgRole.OWNER.value,
        )
        await self._seed_bundled_skills(org.id, user_id)
        await self._seed_system_agents(org.id, user_id)
        return org

    async def _authority(
        self,
        *,
        org_id: UUID,
        requester_id: UUID,
        membership: OrganizationMember,
        key_scopes: frozenset[Perm] | None = None,
        authority: Principal | None = None,
    ) -> Principal:
        """Request authority for nested org gates (aligned with route `holds`)."""
        if authority is not None:
            bag = replace(
                authority,
                active_member_role=membership.role,
                role_perms=membership.role_perms,
                custom_role_id=membership.custom_role_id,
                organization_id=org_id,
            )
            if key_scopes is not None:
                bag = replace(bag, key_scopes=key_scopes)
            return bag
        # No request bag: role (+ optional key ceiling) only. Routes pass
        # authority= so app-admin bypass stays aligned with admission.
        bag = PrincipalService(self.db).for_membership_role(
            user_id=requester_id,
            organization_id=org_id,
            role=membership.role,
            role_perms=membership.role_perms,
            custom_role_id=membership.custom_role_id,
        )
        if key_scopes is not None:
            bag = replace(
                bag,
                key_scopes=key_scopes,
                api_key_id=requester_id,
                deployment_admin_granted=False,
            )
        return bag

    async def update(
        self,
        org_id: UUID,
        data: OrganizationUpdate,
        requester_id: UUID,
        key_scopes: frozenset[Perm] | None = None,
        mfa_verified: bool = False,
        *,
        authority: Principal | None = None,
    ) -> Organization:
        """Update org metadata and settings.

        Three permissions decide this PATCH, each covering the fields it names:
        `org:settings` for the metadata (name, avatar), `budgets:manage` for the monthly spending cap, `approvals:decide`
        for whether chat sessions may waive approvals. The built-in Owner and Admin hold all three, so
        nothing changes for them - but the catalog advertises each as its own
        entitlement, and a permission the matrix shows and no endpoint consults
        is a row that means nothing.

        The waiver is gated on `approvals:decide` rather than on `org:settings`
        because of what it is: raising the ceiling on standing consent is a
        decision about the approval queue, and somebody who may not decide one
        approval should not be able to switch the queue off for every
        conversation (#925).

        `public_live_data` - whether a page's data may reach anonymous visitors - is
        `org:settings` (Owner or Admin), signed in as themselves: nobody impersonating
        them changes it (saving the value it already has is not a change), since it
        widens who reads the organization's tables. Audited
        `organization.public_live_data_changed` with the old and the new value.

        The speech-to-text default falls under `org:settings` with the metadata,
        and is validated only when one of its fields is named - so a rename never
        trips over a default that went stale (#1797). Choosing, changing or
        clearing the transcription server decides where every recording goes, so
        it is audited `organization.speech_server_changed` with the connection
        ids before and after; the servers it reads are locked before anything is
        written (`_hold_speech_servers`). Calls and dictation are
        switched on per agent. Text-to-speech defaults are a separate group,
        inherited only by agents that explicitly choose them.

        `key_scopes` are those of the API key the request came with, `None` for
        a session: each field's permission must be one the key was issued for
        too, or a key narrowed to `org:settings` reaches the budget and the
        waiver through its issuer's whole role.
        """
        org, membership = await self.get_for_user(org_id, requester_id)
        bag = await self._authority(
            org_id=org_id,
            requester_id=requester_id,
            membership=membership,
            key_scopes=key_scopes,
            authority=authority,
        )

        def holds(perm: Perm) -> bool:
            return PrincipalService.holds(bag, perm)

        wants_budget = "monthly_budget_usd" in data.model_fields_set
        wants_proactive = data.proactive_limit_usd is not None or bool(
            data.model_fields_set & _PROACTIVE_FIELDS
        )
        wants_color = "avatar_color" in data.model_fields_set
        wants_waiver = "chat_may_waive_approvals" in data.model_fields_set
        wants_trust = "routines_may_trust_agent" in data.model_fields_set
        wants_own_approvals = "members_approve_own_accounts" in data.model_fields_set
        wants_public_data = "public_live_data" in data.model_fields_set
        wants_metadata = bool(
            data.model_fields_set
            - {
                "monthly_budget_usd",
                "proactive_limit_usd",
                "monetary_inputs",
                "chat_may_waive_approvals",
                "routines_may_trust_agent",
                "members_approve_own_accounts",
                "public_live_data",
            }
            - _PROACTIVE_FIELDS
        )
        if wants_metadata and not holds(Perm.ORG_SETTINGS):
            raise AuthorizationError(message="Only Owner or Admin can update the organization")
        if (wants_budget or wants_proactive) and not holds(Perm.BUDGETS_MANAGE):
            raise AuthorizationError(message="Changing a spending limit requires 'budgets:manage'")
        if wants_waiver and not holds(Perm.APPROVALS_DECIDE):
            raise AuthorizationError(
                message="Changing whether chats may waive approvals requires 'approvals:decide'"
            )
        if wants_trust and not holds(Perm.APPROVALS_DECIDE):
            raise AuthorizationError(
                message="Changing whether routines may trust their agent requires 'approvals:decide'"
            )
        if wants_own_approvals and not holds(Perm.APPROVALS_DECIDE):
            raise AuthorizationError(
                message=(
                    "Changing whether members may approve calls through their own accounts "
                    "requires 'approvals:decide'"
                )
            )

        if wants_public_data and not holds(Perm.ORG_SETTINGS):
            raise AuthorizationError(
                message="Changing whether pages may show data publicly requires 'org:settings'"
            )
        if (
            wants_public_data
            and data.public_live_data != org.public_live_data
            and current_impersonator() is not None
        ):
            raise AuthorizationError(
                message=(
                    "Changing whether pages may show data publicly is not allowed while "
                    "impersonating another account."
                )
            )

        if data.model_fields_set & _SPEECH_FIELDS:
            await self._hold_speech_servers(org, data)

        if data.require_mfa is not None and data.require_mfa != org.require_mfa:
            require_policy_editor(
                mfa_verified and key_scopes is None and current_impersonator() is None
            )
            before_mfa = org.require_mfa is True
            org = await organization_repo.set_required_mfa(self.db, org, required=data.require_mfa)
            await record_audit(
                self.db,
                actor_user_id=requester_id,
                organization_id=org.id,
                action="organization.mfa_policy_changed",
                target_type="organization",
                target_id=str(org.id),
                details={"from": before_mfa, "to": data.require_mfa},
            )
        if "console_role_defaults" in data.model_fields_set:
            org = await organization_repo.set_console_role_defaults(
                self.db,
                org,
                changes={
                    role.value: value.changes() if value is not None else None
                    for role, value in data.console_role_defaults.items()
                }
                if data.console_role_defaults is not None
                else None,
            )
        if "console_notices" in data.model_fields_set:
            org = await organization_repo.set_console_notices(
                self.db,
                org,
                changes=data.console_notices.changes()
                if data.console_notices is not None
                else None,
            )
        console_fields = data.model_fields_set & {"console_role_defaults", "console_notices"}
        if console_fields:
            await record_audit(
                self.db,
                actor_user_id=requester_id,
                organization_id=org.id,
                action="organization.console_presentation_changed",
                target_type="organization",
                target_id=str(org.id),
                details={"fields": sorted(console_fields)},
            )
        if "currency" in data.model_fields_set and data.currency != org.currency:
            currencies = await CurrencyService(self.db).settings()
            if data.currency is not None and data.currency not in currencies.rates:
                raise refused_field("currency", "Choose a currency with a configured exchange rate")
            org = await organization_repo.set_currency(
                self.db,
                org,
                currency=data.currency,
                reporting_quote=ReportingQuote.from_settings(currencies, data.currency).model_dump(
                    mode="json"
                ),
            )

        if "member_setup" in data.model_fields_set:
            org = await self._set_member_setup(org, data.member_setup)

        if "onboarding_reminders" in data.model_fields_set:
            org = await organization_repo.set_onboarding_reminders(
                self.db,
                org,
                changes=data.onboarding_reminders.changes()
                if data.onboarding_reminders is not None
                else None,
            )

        if "chat_cost_visibility" in data.model_fields_set:
            before_visibility = org.chat_cost_visibility
            org = await organization_repo.set_chat_cost_visibility(
                self.db, org, policy=data.chat_cost_visibility
            )
            if before_visibility != org.chat_cost_visibility:
                await record_audit(
                    self.db,
                    actor_user_id=requester_id,
                    organization_id=org.id,
                    action="organization.chat_cost_visibility_changed",
                    target_type="organization",
                    target_id=str(org.id),
                    details={"from": before_visibility, "to": org.chat_cost_visibility},
                )

        if data.model_fields_set & {"attachment_reader", "attachment_reader_connection_id"}:
            org = await self._set_attachment_reader(
                org,
                data,
                requester_id=requester_id,
                may_view_connections=holds(Perm.CONNECTIONS_VIEW),
            )

        if "chat_home_defaults" in data.model_fields_set:
            org = await organization_repo.set_chat_home_defaults(
                self.db,
                org,
                changes=data.chat_home_defaults.changes()
                if data.chat_home_defaults is not None
                else None,
            )

        money_values = {}
        if wants_budget:
            money_values["monthly_budget_usd"] = data.monthly_budget_usd
        if data.proactive_limit_usd is not None:
            money_values["proactive_limit_usd"] = data.proactive_limit_usd
        if money_values or data.monetary_inputs:
            terms = await MonetaryService(self.db).terms(
                org.id,
                values=money_values,
                inputs=data.monetary_inputs,
                previous=org.monetary_terms,
            )
            await set_monetary_terms(self.db, org, terms=terms, fields=frozenset(money_values))

        if wants_budget:
            # Keyed on the field being named, not on its value: an explicit
            # `null` lifts the ceiling, and every other PATCH must leave it
            # exactly where it was.
            org = await organization_repo.set_monthly_budget(
                self.db, org, limit_usd=data.monthly_budget_usd
            )

        if data.proactive_limit_usd is not None:
            org = await organization_repo.set_proactive_limit(
                self.db, org, limit_usd=data.proactive_limit_usd
            )

        if data.model_fields_set & _PROACTIVE_FIELDS:
            org = await self._apply_proactivity(org, data)

        if data.model_fields_set & _WELCOME_FIELDS:
            org = await organization_repo.set_welcome_dm(
                self.db,
                org,
                enabled=(
                    org.welcome_dm_enabled
                    if data.welcome_dm_enabled is None
                    else data.welcome_dm_enabled
                ),
                text=(
                    (data.welcome_dm_text or "").strip() or None
                    if "welcome_dm_text" in data.model_fields_set
                    else org.welcome_dm_text
                ),
            )

        if data.max_agents_per_chat is not None:
            org = await organization_repo.set_max_agents_per_chat(
                self.db, org, limit=data.max_agents_per_chat
            )

        if wants_color:
            # Same field-named-not-valued rule: `null` resets the colour to auto.
            org = await organization_repo.set_avatar_color(self.db, org, color=data.avatar_color)

        if wants_waiver and data.chat_may_waive_approvals is not None:
            org = await organization_repo.set_chat_approval_waiver(
                self.db, org, allowed=data.chat_may_waive_approvals
            )

        if (
            wants_own_approvals
            and data.members_approve_own_accounts is not None
            and data.members_approve_own_accounts != org.members_approve_own_accounts
        ):
            before = org.members_approve_own_accounts
            org = await organization_repo.set_own_account_approvals(
                self.db, org, allowed=data.members_approve_own_accounts
            )
            if not org.members_approve_own_accounts:
                await agent_run_repo.reserve_own_account_approvals(self.db, organization_id=org.id)
            await record_audit(
                self.db,
                actor_user_id=requester_id,
                organization_id=org.id,
                action="organization.own_account_approvals_changed",
                target_type="organization",
                target_id=str(org.id),
                details={"from": before, "to": org.members_approve_own_accounts},
            )

        if (
            wants_trust
            and data.routines_may_trust_agent is not None
            and data.routines_may_trust_agent != org.routines_may_trust_agent
        ):
            before = org.routines_may_trust_agent
            org = await organization_repo.set_routine_trust(
                self.db, org, allowed=data.routines_may_trust_agent
            )
            await record_audit(
                self.db,
                actor_user_id=requester_id,
                organization_id=org.id,
                action="organization.routine_trust_changed",
                target_type="organization",
                target_id=str(org.id),
                details={"from": before, "to": org.routines_may_trust_agent},
            )

        if (
            wants_public_data
            and data.public_live_data is not None
            and data.public_live_data != org.public_live_data
        ):
            before = org.public_live_data
            org = await organization_repo.set_public_live_data(
                self.db, org, allowed=data.public_live_data
            )
            await record_audit(
                self.db,
                actor_user_id=requester_id,
                organization_id=org.id,
                action="organization.public_live_data_changed",
                target_type="organization",
                target_id=str(org.id),
                details={"from": before, "to": org.public_live_data},
            )
        if data.rooms_enabled is not None and data.rooms_enabled != org.rooms_enabled:
            before = org.rooms_enabled
            org = await organization_repo.set_rooms_enabled(
                self.db, org, enabled=data.rooms_enabled
            )
            await record_audit(
                self.db,
                actor_user_id=requester_id,
                organization_id=org.id,
                action="organization.rooms_changed",
                target_type="organization",
                target_id=str(org.id),
                details={"from": before, "to": org.rooms_enabled},
            )
        if data.public_agenticos_attribution is not None:
            org = await organization_repo.set_public_agenticos_attribution(
                self.db, org, enabled=data.public_agenticos_attribution
            )
        if data.model_fields_set & _SPEECH_FIELDS:
            server_before = org.speech_to_text_service_id
            org = await self._apply_speech_settings(
                org, data, may_view_connections=holds(Perm.CONNECTIONS_VIEW)
            )
            if org.speech_to_text_service_id != server_before:
                await record_audit(
                    self.db,
                    actor_user_id=requester_id,
                    organization_id=org.id,
                    action="organization.speech_server_changed",
                    target_type="organization",
                    target_id=str(org.id),
                    details={
                        "from": str(server_before) if server_before else None,
                        "to": (
                            str(org.speech_to_text_service_id)
                            if org.speech_to_text_service_id
                            else None
                        ),
                    },
                )

        if "text_to_speech" in data.model_fields_set:
            await TextToSpeechSettingsService(self.db).validate_defaults(
                org.id, data.text_to_speech
            )
            org = await organization_repo.set_text_to_speech(
                self.db,
                org,
                defaults=data.text_to_speech.model_dump(mode="json")
                if data.text_to_speech is not None
                else None,
            )

        return await organization_repo.update(
            self.db,
            org,
            name=data.name,
            avatar_url=data.avatar_url,
        )

    async def _set_attachment_reader(
        self,
        org: Organization,
        data: OrganizationUpdate,
        *,
        requester_id: UUID,
        may_view_connections: bool,
    ) -> Organization:
        """Choose what reads documents attached to the organization's chats (#3986).

        A connection is checked as a collection's parser is: a document parser of
        this organization's, switched on, and one that carries a key is named only
        with `connections:view` (Codex on #3991), unless it already is the default.
        Files already uploaded keep their text; a turn reads one again only for an
        agent whose reader differs from it.
        """
        kind = reader_kind(data.attachment_reader or org.attachment_reader)
        connection_id = data.attachment_reader_connection_id if kind == "connection" else None
        if kind == "connection":
            if connection_id is None:
                raise refused_field(
                    "attachment_reader_connection_id",
                    "Choose the document parser connection that reads attachments.",
                )
            connection = await IngestionConfigService(self.db).document_parser_service(
                org.id, connection_id, field="attachment_reader_connection_id"
            )
            if (
                connection.secret_id is not None
                and not may_view_connections
                and connection.id != org.attachment_reader_connection_id
            ):
                raise AuthorizationError(
                    message="Naming a keyed document parser connection requires 'connections:view'"
                )
        before = (org.attachment_reader, org.attachment_reader_connection_id)
        org = await organization_repo.set_attachment_reader(
            self.db, org, reader=kind, connection_id=connection_id
        )
        if before != (kind, connection_id):
            await record_audit(
                self.db,
                actor_user_id=requester_id,
                organization_id=org.id,
                action="organization.attachment_reader_changed",
                target_type="organization",
                target_id=str(org.id),
                details={
                    "from": before[0],
                    "to": kind,
                    "connection_id": str(connection_id) if connection_id else None,
                },
            )
        return org

    async def _set_member_setup(
        self, org: Organization, policy: MemberSetupPolicy | None
    ) -> Organization:
        if policy is not None and policy.start_agent_id is not None:
            agent = await agent_repo.get(self.db, policy.start_agent_id, organization_id=org.id)
            if (
                agent is None
                or agent.status != AgentStatus.PUBLISHED
                or agent.visibility not in (Visibility.ORG, Visibility.TEAM)
                or agent.kind != AgentKind.AGENT
                or agent.system_key is not None
            ):
                raise refused_field(
                    "member_setup.start_agent_id", "Choose a published shared agent"
                )
        if policy is not None and policy.default_model_profile_id is not None:
            profiles = {
                profile.id: profile
                for profile in await credential_repo.list_profiles(self.db, organization_id=org.id)
            }
            profile = profiles.get(policy.default_model_profile_id)
            if profile is None or not choosable_for_others(profile, profiles):
                raise refused_field(
                    "member_setup.default_model_profile_id",
                    "Choose a chat model the organization can use",
                )
        return await organization_repo.set_member_setup(
            self.db, org, policy=policy.model_dump(mode="json") if policy is not None else None
        )

    async def _apply_proactivity(self, org: Organization, data: OrganizationUpdate) -> Organization:
        """Merge the named proactivity fields over the stored ones, check, and write.

        The model is chosen, never defaulted (#2301): the work spends money nobody
        asked for in the moment. It may be on without one (#3959): nothing that
        calls a model runs until a model is chosen, and the morning briefing says
        so to whoever may choose it. A profile named must be one of this
        organization's.
        """
        named = data.model_fields_set
        enabled = (
            org.proactive_enabled if data.proactive_enabled is None else data.proactive_enabled
        )
        watches = (
            org.proactive_watches_enabled
            if data.proactive_watches_enabled is None
            else data.proactive_watches_enabled
        )
        profile_id = (
            data.proactive_model_profile_id
            if "proactive_model_profile_id" in named
            else org.proactive_model_profile_id
        )
        if profile_id is not None and ("proactive_model_profile_id" in named or enabled):
            profile = await credential_repo.get_profile(self.db, profile_id, organization_id=org.id)
            if profile is None:
                raise refused_field(
                    "proactive_model_profile_id", "That model is not one of this organization's"
                )
            outputs = model_outputs(profile.provider, profile.model, base_url=profile.base_url)
            if not outputs.chat and (enabled or profile_id != org.proactive_model_profile_id):
                raise refused_field(
                    "proactive_model_profile_id",
                    not_chat_refusal(profile.label, profile.model, outputs),
                )
        org = await organization_repo.set_proactivity(
            self.db,
            org,
            enabled=enabled,
            model_profile_id=profile_id,
            days=org.proactive_days if data.proactive_days is None else data.proactive_days,
            hour=org.proactive_hour if data.proactive_hour is None else data.proactive_hour,
            timing=org.proactive_timing if data.proactive_timing is None else data.proactive_timing,
        )
        return await organization_repo.set_watch_policy(
            self.db,
            org,
            enabled=watches,
            min_minutes=(
                org.proactive_watch_min_minutes
                if data.proactive_watch_min_minutes is None
                else data.proactive_watch_min_minutes
            ),
        )

    async def _hold_speech_servers(self, org: Organization, data: OrganizationUpdate) -> None:
        """Lock the transcription servers this PATCH reads, then the organization's row.

        Before `update` writes or audits anything, in the order a move or a
        deletion of a server takes the same locks (`ServiceConnectionService`):
        the server, then the organizations naming it, then their audit chains.
        Locked after a write or an audit, the server closed a cycle with that
        edit, which Postgres broke by aborting one of the two.

        The server named and the one stored are both held, sorted, so two PATCHes
        swapping servers take them in one order. The organization's speech
        settings are then re-read under its row lock: a move or a deletion
        committed since the request read them unnamed the server, and the PATCH
        sees that rather than the session's copy. A server another PATCH named
        in that gap is not held, and taking it now would invert the order, so
        the request is refused and retried.

        The servers are held `FOR NO KEY UPDATE`, which excludes an edit of the
        server (a move among them), its deletion, another PATCH and the
        organization's purge as `FOR UPDATE` did, but not the `FOR KEY SHARE` of
        a transcription's usage row naming the server. That lock lasts until the
        transcription commits - a channel turn's, after its last voice note - and
        a deployment's server is shared: under `FOR UPDATE` one organization's
        PATCH waited for another organization's turns, and for good under a stream
        of them overlapping, which Postgres lets past a `FOR UPDATE` already
        waiting.

        Raises:
            ConcurrentChangeError: If the stored server changed to one not held.
            NotFoundError: If the organization was deleted while this waited.
        """
        stored = org.speech_to_text_service_id
        named = (
            data.speech_to_text_service_id
            if "speech_to_text_service_id" in data.model_fields_set
            else None
        )
        held = sorted({service_id for service_id in (stored, named) if service_id is not None})
        for service_id in held:
            await service_connection_repo.get_visible(
                self.db, service_id, organization_id=org.id, for_no_key_update=True
            )
        if await organization_repo.hold_speech_settings(self.db, org) is None:
            raise NotFoundError(message="Organization not found", details={"org_id": str(org.id)})
        if org.speech_to_text_service_id is not None and org.speech_to_text_service_id not in held:
            raise ConcurrentChangeError(
                message=(
                    "The organization's transcription server changed while saving. "
                    "Nothing was saved; try again."
                ),
                details={"service_id": org.speech_to_text_service_id},
            )

    async def _apply_speech_settings(
        self, org: Organization, data: OrganizationUpdate, *, may_view_connections: bool
    ) -> Organization:
        """Merge the named speech fields over the stored ones, check the result, write it.

        Checked after the merge, because the rules span fields: a pair must be one
        the catalog offers, and it is sent with a key named beside it - an
        organization-visible API key for that provider
        (`SpeechToTextSettingsService.key_problem`), since the platform spends
        it for everybody. No pair here is allowed: an agent may carry its own
        (`SpeechToTextSpec`), and one that has none dictates in the browser.

        A pair on a provider reached through a connection (`openai_compatible`)
        names a `speech` service connection instead of a key (`_speech_server`):
        the server's address, and its key if it wants one, are the connection's.
        Switching between the two clears whichever of the key and the server the
        new pair does not take; naming the wrong one is refused.

        Only what the request changes is checked: the pair and its key when it
        names the provider, the model or the key. A rename never trips over a
        pair that went stale after its model was withdrawn or its key deleted. A
        refusal names a field the request sent.

        `null` clears the provider, the model, the key and the language; on the
        length, which cannot be empty, it leaves the stored value alone. Clearing the pair clears its key with it - a key left behind
        would ride along to whichever provider is chosen next.
        """
        named = data.model_fields_set
        provider = (
            data.speech_to_text_provider
            if "speech_to_text_provider" in named
            else org.speech_to_text_provider
        )
        model = (
            data.speech_to_text_model
            if "speech_to_text_model" in named
            else org.speech_to_text_model
        )
        secret_id = (
            data.speech_to_text_secret_id
            if "speech_to_text_secret_id" in named
            else org.speech_to_text_secret_id
        )
        service_id = (
            data.speech_to_text_service_id
            if "speech_to_text_service_id" in named
            else org.speech_to_text_service_id
        )
        language = (
            data.speech_to_text_language
            if "speech_to_text_language" in named
            else org.speech_to_text_language
        )
        max_seconds = data.dictation_max_seconds or org.dictation_max_seconds
        pair_field = (
            "speech_to_text_model"
            if "speech_to_text_model" in named
            else "speech_to_text_provider"
            if "speech_to_text_provider" in named
            else None
        )
        key_named = "speech_to_text_secret_id" in named
        server_named = "speech_to_text_service_id" in named
        if pair_field is not None or key_named or server_named:
            field = pair_field or (
                "speech_to_text_secret_id" if key_named else "speech_to_text_service_id"
            )
            key_field = "speech_to_text_secret_id" if key_named else field
            server_field = "speech_to_text_service_id" if server_named else field
            if provider is None or model is None:
                if provider is not None or model is not None:
                    raise refused_field(
                        field, "Choose a provider and a model together, or clear both."
                    )
                if key_named and secret_id is not None:
                    raise refused_field(
                        key_field, "A key goes with a provider and a model - choose those first."
                    )
                if server_named and service_id is not None:
                    raise refused_field(
                        server_field,
                        "A server goes with a provider and a model - choose those first.",
                    )
                secret_id = None
                service_id = None
            elif not speech_to_text.is_offered(provider, model):
                raise refused_field(
                    field, "That provider does not offer this model for transcription."
                )
            elif speech_to_text.via_connection(provider):
                if key_named and secret_id is not None:
                    raise refused_field(
                        key_field,
                        "A self-hosted server is named instead of a key; its key, if it "
                        "wants one, is chosen on its connection.",
                    )
                secret_id = None
                if service_id is None:
                    raise refused_field(
                        server_field, "Choose the transcription server to send recordings to."
                    )
                server = await self._speech_server(
                    org.id,
                    service_id,
                    provider=provider,
                    field=server_field,
                    may_view=may_view_connections,
                )
                if (
                    server.requires_key
                    and not may_view_connections
                    and server.id != org.speech_to_text_service_id
                ):
                    raise AuthorizationError(
                        message="Naming a keyed transcription server requires 'connections:view'"
                    )
            elif server_named and service_id is not None:
                raise refused_field(
                    server_field,
                    f"{provider} is reached at its own address with a key; a server is "
                    "named only for a self-hosted provider.",
                )
            elif secret_id is None:
                raise refused_field(key_field, f"Choose a key for {provider} to transcribe with.")
            else:
                problem = await SpeechToTextSettingsService(self.db).key_problem(
                    secret_id, organization_id=org.id, provider=provider, ctx=None
                )
                if problem is not None:
                    raise refused_field(key_field, problem)
            if not speech_to_text.via_connection(provider):
                service_id = None
        if (
            "speech_to_text_language" in named
            and language is not None
            and language not in speech_to_text.LANGUAGES
        ):
            raise refused_field(
                "speech_to_text_language", "Transcription does not accept that language code."
            )
        return await organization_repo.set_speech_settings(
            self.db,
            org,
            provider=provider,
            model=model,
            secret_id=secret_id,
            service_id=service_id,
            language=language,
            max_seconds=max_seconds,
        )

    async def _speech_server(
        self,
        organization_id: UUID,
        service_id: UUID,
        *,
        provider: str,
        field: str,
        may_view: bool,
    ) -> ServiceConnection:
        """The `speech` connection a pair on `provider` may be sent to, refused on `field`.

        The organization's own or the deployment's, of that provider, and switched
        on - the rules a collection's OCR or parser connection is held to. A
        refusal names the connection only to a caller holding `connections:view`
        (`may_view`), as the ML API's does: the list of connections is theirs.

        Already locked by `_hold_speech_servers`, before the PATCH wrote or
        audited anything, and held until the settings commit: moving a server
        unnames it (`ServiceConnectionService.update`, which locks it first
        too), so a choice and a move of the same server take turns. Otherwise a
        move committed between this read and the settings write would leave the
        organization naming a server at an address nobody holding `org:settings`
        chose. Read under the same `FOR NO KEY UPDATE` again here, which waits for
        nothing, so the row checked is the one under the lock; `FOR UPDATE` would
        wait for the usage rows that lock lets through.
        """
        row = await service_connection_repo.get_visible(
            self.db, service_id, organization_id=organization_id, for_no_key_update=True
        )
        if row is None:
            raise refused_field(field, "That service connection is not one this may name.")
        named = f"'{row.name}'" if may_view else "That connection"
        if row.kind != ServiceConnectionKind.SPEECH.value or row.provider != provider:
            raise refused_field(field, f"{named} is not a transcription server for {provider}.")
        if not row.is_active:
            raise refused_field(field, f"{named} is turned off. Turn it on, or choose another.")
        return row

    async def delete(
        self,
        org_id: UUID,
        requester_id: UUID,
        *,
        mfa_verified: bool = False,
        authority: Principal | None = None,
    ) -> None:
        """Delete org. Requires OWNER role. Personal orgs cannot be deleted."""
        org, membership = await self.get_for_user(org_id, requester_id)

        if org.is_personal:
            raise BadRequestError(message="Personal organization cannot be deleted")
        bag = await self._authority(
            org_id=org_id,
            requester_id=requester_id,
            membership=membership,
            authority=authority,
        )
        if not PrincipalService.holds(bag, Perm.ORG_DELETE):
            raise AuthorizationError(message="Only the Owner can delete the organization")

        if org.require_mfa is True:
            require_policy_session(verified=mfa_verified, organization_id=org.id)
        details = {"name": org.name, "slug": org.slug}
        await self.purge(org)
        # After the purge's row locks, as `record_audit` asks. Written before them,
        # it held the chain while the purge went on to lock the organization and its
        # connections, and a settings change or a connection's edit takes those
        # first and this chain last. The trail is not one of the organization's
        # rows, so the deletion stays on record once nothing else is.
        await record_audit(
            self.db,
            actor_user_id=requester_id,
            organization_id=org.id,
            action="organization.deleted",
            target_type="organization",
            target_id=str(org.id),
            details=details,
        )

    async def _lock_connections_to_delete(self, org_id: UUID) -> None:
        """Lock the organization's connections for its cascade, or refuse the deletion.

        In a savepoint, so the failed `NOWAIT` leaves the transaction usable for
        the refusal.

        Raises:
            ConcurrentChangeError: Another transaction holds one of them.
        """
        try:
            async with self.db.begin_nested():
                await service_connection_repo.lock_owned_nowait(self.db, [org_id])
        except DBAPIError as failed:
            if getattr(failed.orig, "sqlstate", None) != LOCK_NOT_AVAILABLE:
                raise
            raise ConcurrentChangeError(
                message=(
                    "The organization's service connections are being changed. "
                    "Nothing was deleted; try again."
                ),
                details={"org_id": org_id},
            ) from failed

    async def purge(self, org: Organization) -> None:
        """Remove an organization and its org-scoped collections, no guards.

        The guards live in :meth:`delete`; this is the shared teardown, also
        reached when a user's account is deleted and their personal org goes with
        them (`app.services.user.UserService.delete`). Org-scoped collections are
        removed explicitly first: `knowledge_bases.organization_id` is
        `ON DELETE SET NULL`, and nulling an org-scoped row violates
        `ck_knowledge_bases_org_scope_has_org` (#9). Personal collections that
        merely carry this org's id are left to the `SET NULL` - but that flips
        their `vector_tenant` to `None` while their rows stay stamped with the
        deleted org, so the deferred cleanup re-stamps those rows to untagged and
        filed under their base, matching the `None` read scope again rather than
        stranding them (#1684, #2537).

        Three locks, in one order. Each doomed collection's
        `COLLECTION_TEARDOWN` lock is taken first, from a snapshot read without
        the row lock, then the organization's service connections, sorted, and
        only then the org row `FOR UPDATE`. A claim takes the teardown lock and
        then the org FK, so a purge that took the org row first would cross it
        into an ABBA deadlock (#1387); a settings PATCH naming a speech server,
        and a move or a deletion of a connection, lock the connection and then
        the org row, which the cascade would otherwise reach the other way
        round. A caller already holding the org row took the connections before
        it too (`UserService._lock_account`).

        The connections are held `FOR NO KEY UPDATE` first, which orders the
        purge against those edits without excluding a write that only references
        a connection (`service_connection_repo.hold_owned` says why). Once the org
        row is held they are locked `FOR UPDATE NOWAIT`, before the cascade would
        wait for them while holding the row: a connection created since the first
        lock, or one a write references through its foreign key before it
        references the organization, is held by a transaction that may be waiting
        for this row. Where that lock cannot be taken the deletion refuses and is
        retried, as for a collection name below. The `FOR UPDATE` still comes
        before the authoritative list-and-delete, so an org-scoped collection inserted
        concurrently (it takes FOR KEY SHARE on this row) cannot slip between the list
        and the DELETE, be nulled by the `SET NULL`, and violate the same CHECK - a
        fresh read under READ COMMITTED (#1115). A collection created in the gap
        between the snapshot and that `FOR UPDATE` is found by the authoritative list
        and has no lock held for it, so it is taken here with `try_hold_name`: waiting
        would be the deadlock the order exists to avoid, and a name this purge
        drops without reserving is a name another organization can claim in the
        commit-to-drop window - adopting a table still holding the deleted
        organization's vectors, which the deferred cleanup then *preserves* on
        seeing the new reference. Where the lock cannot be taken, a claim for that
        very name is in flight and nothing this transaction does can make the drop
        safe, so it refuses and is retried rather than leaking (#1389).

        Each collection's document rows go before its identifiers do:
        `rag_documents` authorization keys on `collection_name`, so a row left
        behind is readable by a later collection permitted the same name (#1116).
        Deleting by `knowledge_base_id` scopes this to the KB being torn down; a
        doc row that shares the name but carries no KB link, and the vectors that
        stay in a shared table kept below, are #913 residuals this cannot reach
        without a tenant column to filter on.

        The external side effects - dropping each physical vector table and
        unlinking the stored uploads - are a cleanup job queued in the purge's own
        transaction (`queue_external_state_cleanup`). It runs only if the
        relational teardown committed, so a final commit that fails rolls back the
        org, KB and doc rows - and the job with them - and leaves none of them
        pointing at a table or a file already gone (#1137); and a process that
        dies after the commit no longer takes the cleanup with it - the job is in
        the database, and a worker retries it (#1274). A collection another organization still references is
        not dropped - `collection_name` is not tenant-unique (#913) - and each name
        that is dropped is reserved in `collection_teardowns`, committed with the
        delete, so a claim of the name in the commit-to-drop window is refused rather
        than adopting the still-populated table (#1362). The durable cleanup job
        is committed with the deletion; a failed table drop retains its reservation
        for the worker or stale-reservation sweep to retry.
        """
        # Teardown locks before the org row lock, from a snapshot read without it,
        # so claim (teardown then org FK) and purge cannot invert into a deadlock
        # (#1387). Sorted, so two purges sharing a name (#913) take it in one order.
        held: set[str] = set()
        snapshot = await knowledge_base_repo.list_org_scoped(self.db, org.id)
        for collection in sorted({kb.collection_name for kb in snapshot}):
            await hold_name(self.db, LockScope.COLLECTION_TEARDOWN, collection)
            held.add(collection)

        await service_connection_repo.hold_owned(self.db, [org.id])
        await organization_repo.get_by_id_for_update(self.db, org.id)
        await self._lock_connections_to_delete(org.id)
        from app.repositories import telephony as phone_repo

        # The org row lock fences new call intents through their foreign key.
        if await phone_repo.organization_has_unfinished_calls(self.db, org.id):
            raise ConflictError(message="End all telephone calls before deleting this organization")
        from app.services.knowledge_base import KnowledgeBaseService

        bases = await knowledge_base_repo.list_org_scoped(self.db, org.id)
        for kb in sorted(bases, key=lambda row: row.collection_name):
            if kb.collection_name not in held and not await try_hold_name(
                self.db, LockScope.COLLECTION_TEARDOWN, kb.collection_name
            ):
                raise ConcurrentChangeError(
                    message="The organization's knowledge collections changed during deletion. Nothing was deleted; try again.",
                    details={"collection_name": kb.collection_name},
                )
            held.add(kb.collection_name)
            await KnowledgeBaseService(self.db).purge(
                kb, cleanup_vectors=self._vector_store is not None
            )

        # A personal base carrying this org's id is left standing by the `SET NULL`,
        # which flips its `vector_tenant` to `None` while its rows stay stamped with
        # the org - stranding them behind the read side's `IS NULL` scope. Each is
        # handed to the deferred cleanup, which untags that base's own rows - and
        # files them under it (#2537) - so they match again. Identified here, under the org lock, before the `SET NULL`:
        # the cleanup re-stamps by the base's own `parent_doc_id`s (resolved at run
        # time), so it touches only its own documents even on a table it shares with
        # this org's own torn-down collection, and never another tenant's rows (#1684).
        restamp_orphans: list[KnowledgeBase] = []
        if self._vector_store is not None:
            restamp_orphans = await knowledge_base_repo.list_personal_carrying_org(self.db, org.id)

        from app.services.sandbox_workspace import SandboxWorkspaceService

        await SandboxWorkspaceService(self.db).purge_personal_coding(organization_id=org.id)
        from app.services.subscription_accounts import queue_organization_wipe

        await queue_organization_wipe(self.db, org.id)
        await organization_repo.delete(self.db, org)

        restamps = [
            Restamp(collection=kb.collection_name, organization_id=org.id, knowledge_base_id=kb.id)
            for kb in restamp_orphans
        ]
        # The images, speech and video its agents generated go in the same job
        # (#2310): their rows cascade with the organization, so the job is the
        # only record of the bytes left. One prefix, which also takes the files
        # written before they were recorded - and why the job is now always queued.
        from app.services.generated_media import organization_directory
        from app.worker.tasks.teardown_tasks import queue_external_state_cleanup

        await queue_external_state_cleanup(
            self.db,
            [],
            [],
            restamps,
            prefixes=[organization_directory(org.id)],
            organization_id=org.id,
            base_purges=[],
        )
        # Whatever the `media` capability offloaded out of any of this tenant's
        # compacted histories. Content-addressed objects record nothing about who
        # still references them, so the tenant's prefix is the outer bound of
        # their lifetime and this is where it ends (#55). Unconditional: it is
        # one directory removal, and a tenant that offloaded nothing has none.
        from app.agents.capabilities.media import organization_prefix_for
        from app.core.background import spawn_after_commit as spawn
        from app.services.file_storage import delete_prefix_best_effort

        spawn(
            self.db,
            delete_prefix_best_effort(organization_prefix_for(org.id)),
            name="org_purge_media",
        )

    async def upload_avatar(
        self,
        org_id: UUID,
        requester_id: UUID,
        file_data: bytes,
        content_type: str | None,
        *,
        mfa_verified: bool = False,
        authority: Principal | None = None,
    ) -> Organization:
        """Replace the organization avatar. Requires ADMIN or OWNER role.

        Raises:
            BadRequestError: If file type or size is invalid.
            AuthorizationError: If requester is not Owner or Admin.
        """
        if content_type not in self._ALLOWED_AVATAR_TYPES:
            raise BadRequestError(message="Only JPEG, PNG, WebP, and GIF images are allowed")
        if len(file_data) > 2 * 1024 * 1024:
            raise BadRequestError(message="Avatar image too large. Maximum 2MB.")

        org, membership = await self.get_for_user(org_id, requester_id)
        bag = await self._authority(
            org_id=org_id,
            requester_id=requester_id,
            membership=membership,
            authority=authority,
        )
        if not PrincipalService.holds(bag, Perm.ORG_SETTINGS):
            raise AuthorizationError(message="Only Owner or Admin can update the org")

        if org.require_mfa is True:
            require_policy_session(verified=mfa_verified, organization_id=org.id)

        storage = get_file_storage()
        if org.avatar_url:
            with contextlib.suppress(Exception):
                await storage.delete(org.avatar_url)
        # Stored under a suffix from the validated type, not the caller's
        # filename, so a valid image is renderable whatever it was named (#702).
        storage_path = await storage.save(
            f"avatars/orgs/{org_id}", avatar_filename(content_type), file_data
        )
        return await organization_repo.update(self.db, org, avatar_url=storage_path)
