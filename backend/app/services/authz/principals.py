"""Principal resolution: the `Principal` each identity origin acts with.

One public method per origin - a request, an API key, a member, a socket member,
an agent-tool member, a deferred member, a job, a trigger fire, a workflow step,
a public surface, a continuation, an agent acting as itself, first-owner
provisioning, notification visibility, channel prompt readers. Origins differ on
purpose (which membership read, whether the app admin bypass is carried, what
refuses), so each method states its own recipe. Callers pass the resolved `Principal`.

Each origin still reports the facts it reads. Admission is `org:act` on the
engine; this service maps a refuse back to today's 404, `None`, or
`PrincipalRevokedError`.
"""

from collections.abc import Iterable
from dataclasses import replace
from typing import Literal, cast
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthenticationError, NotFoundError
from app.core.permissions import CUSTOM_ROLE, OrgRoleName, Perm, RoleGrants, Scope
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.api_key import ApiKey
from app.db.models.organization import OrganizationMember
from app.db.models.resource_grant import GrantLevel
from app.db.models.user import User
from app.db.models.workflow_run import WorkflowRun
from app.repositories import member_repo, user_repo
from app.services.access import AGENT, ResourceType
from app.services.authz.types import (
    Action,
    Credential,
    Execution,
    OrganizationTarget,
    Principal,
)


def _custom_role_id(member: OrganizationMember | Principal | None) -> UUID | None:
    if member is None:
        return None
    role = getattr(member, "role", None) or getattr(member, "active_member_role", None)
    return member.custom_role_id if role == CUSTOM_ROLE else None


def _role_perms(member: OrganizationMember | Principal | None) -> RoleGrants | None:
    if member is None:
        return None
    role = getattr(member, "role", None) or getattr(member, "active_member_role", None)
    return member.role_perms if role == CUSTOM_ROLE else None


class PrincipalService:
    """Builds the principal each identity origin acts with, from current state."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    def _admitted(self, facts: Principal) -> bool:
        """Whether `org:act` admits these facts. The engine owns the rule."""
        from app.services.authz.engine import AuthorizationService

        return (
            AuthorizationService(self.db)
            .decide(
                facts,
                Action.ORG_ACT,
                OrganizationTarget(organization_id=facts.organization_id),
            )
            .allowed
        )

    def from_request(
        self, *, user: User, membership: OrganizationMember | None, organization_id: UUID
    ) -> Principal:
        """A signed-in person's facts in `organization_id`, for a console request.

        Takes the user and membership the request already resolved, so reading them,
        MFA and attribution stay in `app.api.deps`. An app admin who is no member is
        admitted with no role - they hold every permission anyway.

        Raises:
            NotFoundError: Not a member, and not an app admin - the same answer as an
                organization that does not exist, so an id cannot be probed.
        """
        from app.core.audit import current_impersonator

        facts = Principal(
            user_id=user.id,
            organization_id=organization_id,
            active_member_role=membership.role if membership else None,
            custom_role_id=_custom_role_id(membership),
            role_perms=_role_perms(membership),
            account_is_app_admin=user.is_app_admin,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=current_impersonator(),
            key_scopes=None,
            deployment_admin_granted=False,
        )
        if not self._admitted(facts):
            raise NotFoundError(
                message="Organization not found or access denied",
                details={"org_id": organization_id},
            )
        return facts

    def for_membership_role(
        self,
        *,
        user_id: UUID,
        organization_id: UUID,
        role: str,
        role_perms: RoleGrants | None = None,
        custom_role_id: UUID | None = None,
        account_is_app_admin: bool = False,
    ) -> Principal:
        """Facts from an already-resolved membership role (no user re-read).

        Used when a service nests permission checks after `get_for_user` and the
        route did not pass its `Principal`. Defaults the account-admin fact
        off; pass `authority=` from the route for bypass-aware holds.
        """
        return Principal(
            user_id=user_id,
            organization_id=organization_id,
            active_member_role=role or None,
            custom_role_id=custom_role_id,
            role_perms=role_perms,
            account_is_app_admin=account_is_app_admin,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

    def for_api_key(
        self,
        key: ApiKey,
        *,
        issuer: User,
        membership: OrganizationMember,
        deployment_admin_granted: bool,
    ) -> Principal:
        """What a key's caller may do: its issuer's current role, narrowed to its scopes.

        Authentication - the key's status, and loading and refusing its issuer,
        membership and organization - is `ApiKeyService`'s and has already run; this
        reads nothing. Account admin and `deployment:admin` are facts; the engine's
        `app_admin_bypass` decides whether bypass applies.
        """
        return Principal(
            user_id=key.user_id,
            organization_id=key.organization_id,
            active_member_role=membership.role or None,
            custom_role_id=_custom_role_id(membership),
            role_perms=_role_perms(membership),
            account_is_app_admin=issuer.is_app_admin,
            execution=Execution.REQUEST,
            credential=Credential.API_KEY,
            impersonator_id=None,
            key_scopes=frozenset(Perm(scope) for scope in key.scopes if scope in Perm),
            deployment_admin_granted=deployment_admin_granted,
            api_key_id=key.id,
            key_internal=key.internal,
            source_run_id=key.source_run_id if key.internal else None,
            source_conversation_id=key.source_conversation_id if key.internal else None,
        )

    async def for_member(self, *, organization_id: UUID, user_id: UUID) -> Principal | None:
        """`user_id` as the member they are now, or `None` when they are not an active one.

        For a run acting for a member: what it does in the organization is done with the
        role they hold at the moment of the call, not the one they held when the run
        began, so someone removed or deactivated mid-conversation stops acting through it
        at once. Read through `member_repo.get_active` for the reason
        `for_public_surface` gives. Unlike that method this never stands anyone in: no
        member, no context.

        Today's `_context` defaults this origin to request execution and a session
        credential, so a live app admin keeps `app_admin_bypass`. Callers that
        rebuild a channel turn overwrite execution after the projection.
        """
        member = await member_repo.get_active(
            self.db, organization_id=organization_id, user_id=user_id
        )
        user = (
            await user_repo.get_by_id(self.db, user_id, refresh=True)
            if member is not None
            else None
        )
        if member is None or user is None or not user.is_active:
            return None
        facts = Principal(
            user_id=user_id,
            organization_id=organization_id,
            active_member_role=member.role,
            custom_role_id=_custom_role_id(member),
            role_perms=_role_perms(member),
            account_is_app_admin=user.is_app_admin,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        return facts if self._admitted(facts) else None

    async def for_agent_tool(
        self, organization_id: UUID | None, user_id: str | None
    ) -> Principal | None:
        """The member a run acts for, with the role they hold now - or `None` when the run
        acts for no member, or they are no longer an active one.

        Run identifiers arrive as text (or not at all). Routes through
        :meth:`for_tool_member` so tools never get `app_admin_bypass` (Q7-A):
        capabilities act as the member (role + grants + key ceiling) at the
        moment of the call, and someone removed mid-conversation stops at once.
        """
        if organization_id is None or user_id is None:
            return None
        try:
            member_id = UUID(user_id)
        except ValueError:
            return None
        return await self.for_tool_member(organization_id=organization_id, user_id=member_id)

    async def for_deferred_member(
        self, *, organization_id: UUID, user_id: UUID
    ) -> Principal | None:
        """`user_id` as the member they are now, for deferred work with nobody at the keyboard.

        Same membership read as :meth:`for_member`. Account admin is a fact;
        `execution=job` so `app_admin_bypass` does not apply (M2/M6).
        """
        member = await member_repo.get_active(
            self.db, organization_id=organization_id, user_id=user_id
        )
        user = (
            await user_repo.get_by_id(self.db, user_id, refresh=True)
            if member is not None
            else None
        )
        if member is None or user is None or not user.is_active:
            return None
        facts = Principal(
            user_id=user_id,
            organization_id=organization_id,
            active_member_role=member.role,
            custom_role_id=_custom_role_id(member),
            role_perms=_role_perms(member),
            account_is_app_admin=user.is_app_admin,
            execution=Execution.JOB,
            # Job execution presents no credential.
            credential=Credential.NONE,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        return facts if self._admitted(facts) else None

    async def for_socket_member(self, *, organization_id: UUID, user: User) -> Principal | None:
        """Live chat/socket membership: active member only, `execution=socket`.

        `get_active` so a deactivated account stops acting the moment the row
        is no longer live. Socket execution keeps `app_admin_bypass` eligible
        the same way a console request is (M6 / Q7).
        """
        member = await member_repo.get_active(
            self.db, organization_id=organization_id, user_id=user.id
        )
        if member is None:
            return None
        # The handshake user can outlive both an admin revocation and this DB session.
        account = await user_repo.get_by_id(self.db, user.id, refresh=True)
        if account is None or not account.is_active:
            return None
        facts = Principal(
            user_id=user.id,
            organization_id=organization_id,
            active_member_role=member.role,
            custom_role_id=_custom_role_id(member),
            role_perms=_role_perms(member),
            account_is_app_admin=account.is_app_admin,
            execution=Execution.SOCKET,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        return facts if self._admitted(facts) else None

    async def for_tool_member(self, *, organization_id: UUID, user_id: UUID) -> Principal | None:
        """Member context for agent tools and non-keyboard reads (Q7-A).

        Active membership only; account-admin fact is forced off so tool paths
        never inherit `app_admin_bypass`. :meth:`for_agent_tool` delegates here;
        live sockets/console keep bypass via :meth:`for_socket_member` /
        :meth:`for_member`.
        """
        member = await member_repo.get_active(
            self.db, organization_id=organization_id, user_id=user_id
        )
        if member is None:
            return None
        facts = Principal(
            user_id=user_id,
            organization_id=organization_id,
            active_member_role=member.role,
            custom_role_id=_custom_role_id(member),
            role_perms=_role_perms(member),
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        return facts if self._admitted(facts) else None

    async def for_deferred_agent_tool(
        self, organization_id: UUID | None, user_id: str | None
    ) -> Principal | None:
        """Like :meth:`for_agent_tool` for jobs and other deferred member-backed work."""
        if organization_id is None or user_id is None:
            return None
        try:
            member_id = UUID(user_id)
        except ValueError:
            return None
        return await self.for_deferred_member(organization_id=organization_id, user_id=member_id)

    async def for_job(
        self,
        *,
        organization_id: UUID,
        user_id: UUID | None,
        api_key_id: UUID | None,
    ) -> Principal | None:
        """The authority background work runs with, rebuilt when the work starts.

        Work queued by a request runs later, under a context it rebuilds rather
        than the request's: whoever started it may have lost their role, and a key
        it was started with may have been narrowed or revoked. So it is the
        starter's role as it is now, narrowed to the key's scopes as they are now
        - a job does no more than the request that started it could do today. A
        job is not the starter talking, so it reads and writes none of their
        personal memory.

        Returns:
            The principal, or `None` when the starter is no longer an active member.

        Raises:
            AuthenticationError: Started with a key that is now revoked, gone or in
                another organization, with `app.services.api_key.KEY_GONE` as the
                message the job's row shows. A key that has only expired still
                stands for the job.
        """
        # `api_key` builds its callers' contexts through this module, so it is
        # imported here rather than at the top.
        from app.services.api_key import KEY_GONE, ApiKeyService

        if api_key_id is not None:
            try:
                principal = await ApiKeyService(self.db).context_for_key(
                    api_key_id, organization_id=organization_id
                )
            except AuthenticationError:
                raise AuthenticationError(message=KEY_GONE) from None
            # Key facts stay; job execution refuses the live bypass (F-107).
            return replace(
                principal,
                execution=Execution.JOB,
                impersonator_id=None,
                subject_is_publisher_fallback=True,
            )
        membership = (
            None
            if user_id is None
            else await member_repo.get_active(
                self.db, organization_id=organization_id, user_id=user_id
            )
        )
        user = None if user_id is None else await user_repo.get_by_id(self.db, user_id)
        if user_id is None or membership is None or user is None:
            return None
        facts = Principal(
            user_id=user_id,
            organization_id=organization_id,
            active_member_role=membership.role,
            custom_role_id=_custom_role_id(membership),
            role_perms=_role_perms(membership),
            account_is_app_admin=user.is_app_admin,
            execution=Execution.JOB,
            credential=Credential.NONE,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            subject_is_publisher_fallback=True,
        )
        return facts if self._admitted(facts) else None

    async def for_trigger_fire(self, trigger: AgentTrigger) -> Principal | None:
        """The creator's current principal, or None if they are gone.

        Re-resolved every fire, never cached on the row: authority is whatever the
        creator's membership says *now*, so a role changed yesterday takes effect
        today. None means there is no membership to take a role from, and the
        caller disables the trigger.

        `get_active`, not `get`: deactivating a user leaves the membership row in
        place, so a plain `get` would rebuild the disabled account's old role and
        keep firing on the schedule (or on a signed delivery the deactivated
        creator still holds the secret for) even though that account is refused
        everywhere a person signs in. Only an account that can still sign in may
        run an agent with nobody at the keyboard.
        """
        from app.services.authz.engine import AuthorizationService

        facts = await self.trigger_fire_facts(trigger)
        if facts is None:
            return None
        decision = await AuthorizationService(self.db).authorize(
            facts,
            Action.ORG_ACT,
            OrganizationTarget(organization_id=trigger.organization_id),
        )
        if not decision.allowed:
            return None
        assert facts.active_member_role is not None
        return facts

    async def for_workflow_dispatch(self, run: WorkflowRun) -> Principal:
        """Who a workflow run's node acts as, checked again at this dispatch.

        Built from the principal pinned at admission, never from a request that no
        longer exists by the time a parked node wakes - and re-checked on every
        dispatch, because that wake can be days later: an account removed from the
        organization or deactivated since it started the run must not keep acting
        through it.

        Every dispatch is deferred work: an active member acts with their current
        role and never the app admin bypass (maintainer decision 2026-12-04). A
        principal removed from the organization or deactivated is refused, as a
        live request would be through `app.api.deps.get_active_organization`. A run
        started with a key is narrowed to that key as it stands now - through
        :meth:`~app.services.api_key.ApiKeyService.context_for_key`, which also
        drops the deployment-admin bypass on rebuild - and to the scopes the run
        was admitted with.

        A run with no principal acts as nobody and is refused. Every route that
        admits a run requires a signed-in subject (`Principal.subject_id`), so the
        only way to get here without one is the account having been deleted since
        (`execution_principal_user_id` is `SET NULL`).

        Whether the principal may still run this workflow is the dispatcher's
        re-check, not this method's.

        Raises:
            PrincipalRevokedError: Any of the above no longer holds.
        """
        # Both modules reach this one through the dispatcher and `api_key`, so they
        # are imported here rather than at the top.
        from app.services.api_key import ApiKeyService
        from app.services.authz.engine import AuthorizationService
        from app.services.workflow_execution.exceptions import PrincipalRevokedError

        facts = await self.workflow_dispatch_facts(run)
        decision = await AuthorizationService(self.db).authorize(
            facts,
            Action.ORG_ACT,
            OrganizationTarget(organization_id=run.organization_id),
        )
        if not decision.allowed:
            raise PrincipalRevokedError()
        user_id = facts.subject_id
        principal = facts
        if run.execution_api_key_id is not None:
            try:
                keyed = await ApiKeyService(self.db).context_for_key(
                    run.execution_api_key_id, organization_id=run.organization_id
                )
            except AuthenticationError as exc:
                raise PrincipalRevokedError() from exc
            if keyed.user_id != user_id:
                raise PrincipalRevokedError()
            # Live key facts replace membership facts. Deferred dispatch never
            # carries the deployment-admin bypass (F-108).
            principal = replace(
                keyed,
                execution=Execution.WORKFLOW_DISPATCH,
                impersonator_id=None,
                deployment_admin_granted=False,
            )
        if run.key_scopes is not None:
            ceiling = frozenset(Perm(scope) for scope in run.key_scopes if scope in Perm)
            principal = replace(
                principal,
                key_scopes=(
                    ceiling if principal.key_scopes is None else ceiling & principal.key_scopes
                ),
            )
        return principal

    async def for_public_surface(
        self,
        *,
        organization_id: UUID,
        publisher_user_id: UUID | None,
        channel_identity_id: UUID | None = None,
    ) -> Principal:
        """The role a turn nobody can name runs under: whoever published the surface.

        A widget on somebody's site, a hosted page behind a link, an agent bound to a
        Slack channel - on all three the person in front of it is anonymous or is a chat
        account with no platform user behind it, and a run still takes a subject: the
        role is what resolves what the agent may reach. So it is the member who
        published, which is both the honest record and the only answer available.

        **`viewer` when they are no longer a member, when their account has been
        deactivated, and when there is no publisher recorded at all.** Their departure
        must not silently *widen* what a public surface reaches, and neither must a row
        old enough to predate the column naming who made it. That is the whole reason
        this method exists rather than the call sites reading a membership each: it
        was written twice - once for `agent_embeds.owner_user_id` and once for
        `agent_exposures.created_by_user_id` - and two copies of an authorization
        decision is one that gets fixed once (#640).

        Deactivation counts as no longer a member, which is why this reads
        `member_repo.get_active` rather than `get`: the membership row survives a
        deactivation, so the plain read left a deactivated Owner's widget, hosted page
        and channel binding running turns at their full authority - an account refused
        on every path a person signs in through, still spending the organization's
        budget.

        `channel_identity_id` is a *different* fact and is only passed through: it
        records who **asked**, while the role comes from who **published**. Merging them
        would make a channel run claim the sender's authority, which is exactly what an
        unlinked sender does not have.
        """
        role = OrgRoleName.VIEWER.value
        membership = None
        if publisher_user_id is not None:
            membership = await member_repo.get_active(
                self.db, organization_id=organization_id, user_id=publisher_user_id
            )
            if membership is not None:
                role = membership.role
        account_admin = False
        if publisher_user_id is not None:
            publisher = await user_repo.get_by_id(self.db, publisher_user_id)
            account_admin = publisher is not None and publisher.is_app_admin
        return Principal(
            user_id=publisher_user_id,
            organization_id=organization_id,
            active_member_role=role,
            custom_role_id=_custom_role_id(membership) if publisher_user_id is not None else None,
            role_perms=_role_perms(membership) if publisher_user_id is not None else None,
            account_is_app_admin=account_admin,
            execution=Execution.CHANNEL,
            # Channel execution presents a session credential.
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            channel_identity_id=channel_identity_id,
            # `user_id` is the publisher standing in for an asker nobody signed in as, so
            # per-user memory must refuse rather than attribute their note to the owner (#788).
            subject_is_publisher_fallback=True,
        )

    async def for_continuation(self, *, organization_id: UUID, user_id: UUID) -> Principal | None:
        """`user_id` as their own request was, for work done on their behalf afterwards.

        Rebuilt the way :meth:`from_request` builds a console request's context: the
        user must exist and be active, the membership is read with `member_repo.get`
        (not `get_active`, which the request does not use), and an app admin who is no
        member is still accepted, with no role - they hold every permission anyway.
        `None` when none of that holds. A continuation a person's decision started
        runs as exactly who made it, no more and no less.
        """
        user = await user_repo.get_by_id(self.db, user_id)
        if user is None or not user.is_active:
            return None
        membership = await member_repo.get(
            self.db, organization_id=organization_id, user_id=user_id
        )
        facts = Principal(
            user_id=user_id,
            organization_id=organization_id,
            active_member_role=membership.role if membership else None,
            custom_role_id=_custom_role_id(membership),
            role_perms=_role_perms(membership),
            account_is_app_admin=user.is_app_admin,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        return facts if self._admitted(facts) else None

    def for_provisioning_owner(
        self,
        *,
        organization_id: UUID,
        owner_id: UUID,
        account_is_app_admin: bool = False,
    ) -> Principal:
        """Setup/seed acting as a named first owner (bootstrap, seed, shipped agents).

        The caller already resolved `owner_id` as that owner. This does **not**
        look up membership or grant `OWNER` to an arbitrary user - the role is
        the provisioning fact. Prefer this over hand-built ``Principal(…,
        role=OWNER)`; never expose a helper that takes any `user_id`` and
        elevates them.
        """
        return Principal(
            user_id=owner_id,
            organization_id=organization_id,
            active_member_role=OrgRoleName.OWNER.value,
            account_is_app_admin=account_is_app_admin,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

    def for_notification_visibility(
        self,
        *,
        recipient: User,
        organization_id: UUID,
        role: str,
        role_perms: RoleGrants | None = None,
        custom_role_id: UUID | None = None,
    ) -> Principal:
        """Recipient standing for a delivery content gate only - not act-as.

        The worker rechecks whether the event is still visible to this person;
        it must not borrow their role for other work.
        """
        # execution stays REQUEST so app_admin_bypass matches the prior hand-built
        # bag; this context is only for gate_for, never for acting as the recipient.
        return Principal(
            user_id=recipient.id,
            organization_id=organization_id,
            active_member_role=role or None,
            custom_role_id=custom_role_id,
            role_perms=role_perms,
            account_is_app_admin=recipient.is_app_admin,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

    def for_channel_prompt_reader(
        self,
        *,
        organization_id: UUID,
        user_id: UUID,
    ) -> Principal:
        """Synthetic viewer used only to re-read parked prompts for a channel offer."""
        return Principal(
            user_id=user_id,
            organization_id=organization_id,
            active_member_role=OrgRoleName.VIEWER.value,
            account_is_app_admin=False,
            execution=Execution.CHANNEL,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

    def for_agent_identity(
        self,
        *,
        organization_id: UUID,
        agent_id: UUID,
        channel_identity_id: UUID | None = None,
        grants: Iterable[tuple[ResourceType, UUID, GrantLevel]] = (),
    ) -> Principal:
        """A context for a run that is the agent itself, acting as no member.

        It has no subject and no role, so it holds no permission: it reaches exactly
        the rows in `grants`, plus `use` on its own agent so the agent can be run. A
        run that answers somebody with no account of their own takes this rather than
        a member's standing, so the person's turn never borrows a role the publisher
        holds.

        Synchronous and reads nothing: the caller names the grants, typically the
        tables the agent's spec lists. `channel_identity_id` is passed through to
        record who asked and decides nothing, as in :meth:`for_public_surface`.
        """
        held = {(AGENT.key, agent_id, GrantLevel.USE.value)}
        held.update(
            (resource_type.key, resource_id, level.value)
            for resource_type, resource_id, level in grants
        )
        return Principal(
            user_id=None,
            organization_id=organization_id,
            active_member_role=None,
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            channel_identity_id=channel_identity_id,
            subject_is_publisher_fallback=True,
            principal_agent_id=agent_id,
            agent_grants=frozenset(held),
        )

    @staticmethod
    def request_facts(
        *,
        user: User,
        admitted: Principal,
        impersonator_id: UUID | None,
        deployment_admin_granted: bool,
    ) -> Principal:
        """Facts from this authenticated request; admission, MFA and attribution already ran."""
        if admitted.subject_id != user.id:
            raise AuthenticationError(message="The authenticated user does not match the subject")
        role = admitted.active_member_role
        return Principal(
            user_id=user.id,
            organization_id=admitted.organization_id,
            active_member_role=role or None,
            custom_role_id=admitted.custom_role_id,
            role_perms=admitted.role_perms,
            account_is_app_admin=user.is_app_admin,
            execution=Execution.REQUEST,
            credential=Credential.SESSION if admitted.api_key_id is None else Credential.API_KEY,
            impersonator_id=impersonator_id,
            key_scopes=admitted.key_scopes,
            deployment_admin_granted=deployment_admin_granted,
            principal_agent_id=admitted.principal_agent_id,
            agent_grants=admitted.agent_grants,
            api_key_id=admitted.api_key_id,
            key_internal=admitted.key_internal,
            channel_identity_id=admitted.channel_identity_id,
            subject_is_publisher_fallback=admitted.subject_is_publisher_fallback,
            fired_as_creator=admitted.fired_as_creator,
            source_run_id=admitted.source_run_id,
            source_conversation_id=admitted.source_conversation_id,
            routine_id=admitted.routine_id,
            routine_source_policy_id=admitted.routine_source_policy_id,
            routine_dispatch_id=admitted.routine_dispatch_id,
            routine_activation_id=admitted.routine_activation_id,
            routine_kind=admitted.routine_kind,
        )

    @staticmethod
    def _with_overrides(
        ctx: Principal,
        *,
        execution: Execution | None = None,
        account_is_app_admin: bool | None = None,
    ) -> Principal:
        updates: dict[str, object] = {}
        if execution is not None:
            updates["execution"] = execution
        if account_is_app_admin is not None:
            updates["account_is_app_admin"] = account_is_app_admin
        return replace(ctx, **updates) if updates else ctx

    @staticmethod
    def holds(
        ctx: Principal,
        perm: Perm,
        *,
        execution: Execution | None = None,
        account_is_app_admin: bool | None = None,
    ) -> bool:
        """Pure permission look-up via engine helpers for a resolved principal.

        Anonymous principals hold nothing. Execution defaults from the bag.
        """
        if ctx.is_anonymous:
            return False
        from app.services.authz.policies import holds_permission

        return holds_permission(
            PrincipalService._with_overrides(
                ctx, execution=execution, account_is_app_admin=account_is_app_admin
            ),
            perm,
        )

    @staticmethod
    def app_admin_bypass_for(
        ctx: Principal,
        *,
        execution: Execution | None = None,
        account_is_app_admin: bool | None = None,
    ) -> bool:
        """Whether `app_admin_bypass` applies for facts carried on `ctx`."""
        if ctx.is_anonymous:
            return False
        from app.services.authz.policies import app_admin_bypass

        return app_admin_bypass(
            PrincipalService._with_overrides(
                ctx, execution=execution, account_is_app_admin=account_is_app_admin
            )
        )

    @staticmethod
    def scope_for(
        ctx: Principal,
        perm: Perm,
        *,
        execution: Execution | None = None,
        account_is_app_admin: bool | None = None,
    ) -> Scope:
        """How far `perm` reaches via engine helpers."""
        if ctx.is_anonymous:
            return Scope.NONE
        from app.services.authz.policies import current_scope

        return current_scope(
            PrincipalService._with_overrides(
                ctx, execution=execution, account_is_app_admin=account_is_app_admin
            ),
            perm,
        )

    @staticmethod
    def key_allows(ctx: Principal, perm: Perm) -> bool:
        """Whether the credential on `ctx` was issued for `perm`."""
        from app.services.authz.policies import key_allows as _key_allows

        return _key_allows(ctx.key_scopes, perm)

    @staticmethod
    def effective_permissions(ctx: Principal) -> dict[Perm, Scope]:
        """Role + key ceiling + bypass for a resolved principal."""
        if ctx.is_anonymous:
            return {}
        from app.services.authz.policies import app_admin_bypass, effective_permissions

        return effective_permissions(
            role=ctx.active_member_role or "",
            role_perms=ctx.role_perms,
            key_scopes=ctx.key_scopes,
            bypass=app_admin_bypass(ctx),
        )

    async def direct_job_facts(self, *, organization_id: UUID, user_id: UUID) -> Principal:
        """Current standing for work started by a session, without a presented credential.

        For the direct classification job only. Improvement jobs can have an issuer key
        and resolve it separately; treating those jobs as session-started would lose its ceiling.
        """
        return await self.job_facts(organization_id=organization_id, user_id=user_id)

    async def job_facts(self, *, organization_id: UUID, user_id: UUID) -> Principal:
        """Session-started background work: current membership, no presented credential."""
        membership = await member_repo.get_active(
            self.db, organization_id=organization_id, user_id=user_id
        )
        user = await user_repo.get_by_id(self.db, user_id)
        return Principal(
            user_id=user_id,
            organization_id=organization_id,
            active_member_role=membership.role
            if membership is not None and user is not None
            else None,
            custom_role_id=_custom_role_id(membership) if user is not None else None,
            role_perms=_role_perms(membership) if user is not None else None,
            account_is_app_admin=user is not None and user.is_app_admin,
            execution=Execution.JOB,
            credential=Credential.NONE,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            # A job is not the starter talking, so it reads and writes none of
            # their personal memory (`for_job`).
            subject_is_publisher_fallback=True,
        )

    async def trigger_fire_facts(self, trigger: AgentTrigger) -> Principal | None:
        if trigger.created_by_user_id is None:
            return None
        membership = await member_repo.get_active(
            self.db,
            organization_id=trigger.organization_id,
            user_id=trigger.created_by_user_id,
        )
        user = (
            await user_repo.get_by_id(self.db, trigger.created_by_user_id)
            if membership is not None
            else None
        )
        return Principal(
            user_id=trigger.created_by_user_id,
            organization_id=trigger.organization_id,
            active_member_role=membership.role if membership is not None else None,
            custom_role_id=_custom_role_id(membership),
            role_perms=_role_perms(membership),
            account_is_app_admin=user is not None and user.is_app_admin,
            execution=Execution.TRIGGER_FIRE,
            credential=Credential.NONE,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            routine_id=trigger.id,
            # The creator is the authority a fire runs under, not a memory end-user:
            # an unattended run reaches no person's store or connections - unless the
            # creator let this trigger act as them (#2027), and then on the terms
            # `fired_as_creator` carries to the run.
            subject_is_publisher_fallback=not trigger.runs_as_creator,
            fired_as_creator=(
                cast(Literal["schedule", "event"], trigger.trigger_type)
                if trigger.runs_as_creator
                else None
            ),
        )

    async def workflow_dispatch_facts(self, run: WorkflowRun) -> Principal:
        """Membership facts for a parked step; key ceiling is applied in :meth:`for_workflow_dispatch`."""
        from app.services.workflow_execution.exceptions import PrincipalRevokedError

        user_id = run.execution_principal_user_id
        if user_id is None:
            raise PrincipalRevokedError()
        user = await user_repo.get_by_id(self.db, user_id)
        if user is None or not user.is_active:
            raise PrincipalRevokedError()
        member = await member_repo.get_active(
            self.db, organization_id=run.organization_id, user_id=user_id
        )
        if member is None:
            raise PrincipalRevokedError()
        # Key scopes and revocation are re-checked once in for_workflow_dispatch via
        # context_for_key; facts here only mark that a key was the admission credential.
        # Deferred work never carries deployment-admin bypass (F-108).
        return Principal(
            user_id=user_id,
            organization_id=run.organization_id,
            active_member_role=member.role,
            custom_role_id=_custom_role_id(member),
            role_perms=_role_perms(member),
            account_is_app_admin=user.is_app_admin,
            execution=Execution.WORKFLOW_DISPATCH,
            credential=(
                Credential.API_KEY if run.execution_api_key_id is not None else Credential.NONE
            ),
            impersonator_id=None,
            key_scopes=(
                frozenset(Perm(scope) for scope in run.key_scopes if scope in Perm)
                if run.key_scopes is not None
                else None
            ),
            deployment_admin_granted=False,
        )

    @staticmethod
    def socket_refresh_facts(
        user: User,
        membership: OrganizationMember | None,
        organization_id: UUID,
    ) -> Principal:
        return Principal(
            user_id=user.id,
            organization_id=organization_id,
            active_member_role=membership.role if membership is not None else None,
            custom_role_id=_custom_role_id(membership),
            role_perms=_role_perms(membership),
            account_is_app_admin=user.is_app_admin,
            execution=Execution.SOCKET,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )

    async def linked_sender_facts(
        self, *, organization_id: UUID, user_id: UUID
    ) -> Principal | None:
        membership = await member_repo.get_active(
            self.db, organization_id=organization_id, user_id=user_id
        )
        user = await user_repo.get_by_id(self.db, user_id)
        if membership is None or user is None or not user.is_active:
            return None
        return Principal(
            user_id=user_id,
            organization_id=organization_id,
            active_member_role=membership.role,
            custom_role_id=_custom_role_id(membership),
            role_perms=_role_perms(membership),
            account_is_app_admin=user.is_app_admin,
            execution=Execution.CHANNEL,
            credential=Credential.NONE,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
