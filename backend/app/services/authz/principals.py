"""Principal resolution: the `AuthContext` each identity origin acts with.

One public method per origin - a request, an API key, a member, an agent tool, a
job, a trigger fire, a workflow step, a public surface, a continuation, an agent
acting as itself. Origins differ on purpose (which membership read, whether the app
admin bypass is carried, what refuses), so each method states its own recipe and
every context is built through `_context`, the one place `is_app_admin` is set.

The refusals here are today's rules, moved word for word from the constructors
they replace; they leave for the decision engine in later milestones
(`docs/plans/authz/AGENTICOS_AUTHZ_CENTRALIZATION_PLAN.md`, §5 [A]).
"""

from collections.abc import Iterable
from dataclasses import replace
from typing import Literal, cast
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AuthenticationError, NotFoundError
from app.core.permissions import AuthContext, OrgRoleName, Perm
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.api_key import ApiKey
from app.db.models.organization import OrganizationMember
from app.db.models.resource_grant import GrantLevel
from app.db.models.user import User
from app.db.models.workflow_run import WorkflowRun
from app.repositories import member_repo, user_repo
from app.services.access import AGENT, ResourceType
from app.services.authz.types import Credential, Execution, Principal


class PrincipalService:
    """Builds the principal each identity origin acts with, from current state."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    def from_request(
        self, *, user: User, membership: OrganizationMember | None, organization_id: UUID
    ) -> AuthContext:
        """A signed-in person's context in `organization_id`, for a console request.

        Takes the user and membership the request already resolved, so reading them,
        MFA and attribution stay in `app.api.deps`. An app admin who is no member is
        admitted with no role - they hold every permission anyway.

        Raises:
            NotFoundError: Not a member, and not an app admin - the same answer as an
                organization that does not exist, so an id cannot be probed.
        """
        if membership is None and not user.is_app_admin:
            raise NotFoundError(
                message="Organization not found or access denied",
                details={"org_id": organization_id},
            )
        return self._context(
            user_id=user.id,
            organization_id=organization_id,
            role=membership.role if membership else "",
            app_admin=user.is_app_admin,
        )

    def for_api_key(
        self,
        key: ApiKey,
        *,
        issuer: User,
        membership: OrganizationMember,
        deployment_admin_granted: bool,
    ) -> AuthContext:
        """What a key's caller may do: its issuer's current role, narrowed to its scopes.

        Authentication - the key's status, and loading and refusing its issuer,
        membership and organization - is `ApiKeyService`'s and has already run; this
        reads nothing. An app admin's key carries the bypass only when its OAuth grant
        holds the deployment-admin scope (`deployment_admin_granted`).
        """
        return replace(
            self._context(
                user_id=key.user_id,
                organization_id=key.organization_id,
                role=membership.role,
                app_admin=bool(issuer.is_app_admin and deployment_admin_granted),
            ),
            api_key_id=key.id,
            key_scopes=frozenset(Perm(scope) for scope in key.scopes if scope in Perm),
            key_internal=key.internal,
            source_run_id=key.source_run_id if key.internal else None,
            source_conversation_id=key.source_conversation_id if key.internal else None,
        )

    async def for_member(self, *, organization_id: UUID, user_id: UUID) -> AuthContext | None:
        """`user_id` as the member they are now, or `None` when they are not an active one.

        For a run acting for a member: what it does in the organization is done with the
        role they hold at the moment of the call, not the one they held when the run
        began, so someone removed or deactivated mid-conversation stops acting through it
        at once. Read through `member_repo.get_active` for the reason
        `for_public_surface` gives. Unlike that method this never stands anyone in: no
        member, no context.
        """
        member = await member_repo.get_active(
            self.db, organization_id=organization_id, user_id=user_id
        )
        user = await user_repo.get_by_id(self.db, user_id) if member is not None else None
        if member is None or user is None:
            return None
        return self._context(
            user_id=user_id,
            organization_id=organization_id,
            role=member.role,
            app_admin=user.is_app_admin,
        )

    async def for_agent_tool(
        self, organization_id: UUID | None, user_id: str | None
    ) -> AuthContext | None:
        """The member a run acts for, with the role they hold now - or `None` when the run
        acts for no member, or they are no longer an active one.

        :meth:`for_member` for a run's own identifiers, which arrive as text, or not at
        all: a capability that acts in the organization on a member's behalf - a table
        write, a workflow started, a page bound to data - acts as who they are at the
        moment of the call, so someone removed mid-conversation stops acting through it
        at once.
        """
        if organization_id is None or user_id is None:
            return None
        try:
            member_id = UUID(user_id)
        except ValueError:
            return None
        return await self.for_member(organization_id=organization_id, user_id=member_id)

    async def for_job(
        self,
        *,
        organization_id: UUID,
        user_id: UUID | None,
        api_key_id: UUID | None,
    ) -> AuthContext | None:
        """The authority background work runs with, rebuilt when the work starts.

        Work queued by a request runs later, under a context it rebuilds rather
        than the request's: whoever started it may have lost their role, and a key
        it was started with may have been narrowed or revoked. So it is the
        starter's role as it is now, narrowed to the key's scopes as they are now
        - a job does no more than the request that started it could do today. A
        job is not the starter talking, so it reads and writes none of their
        personal memory.

        Returns:
            The context, or `None` when the starter is no longer an active member.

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
                ctx = await ApiKeyService(self.db).context_for_key(
                    api_key_id, organization_id=organization_id
                )
            except AuthenticationError:
                raise AuthenticationError(message=KEY_GONE) from None
            return replace(ctx, subject_is_publisher_fallback=True)
        membership = (
            None
            if user_id is None
            else await member_repo.get_active(
                self.db, organization_id=organization_id, user_id=user_id
            )
        )
        if user_id is None or membership is None:
            return None
        return replace(
            self._context(
                user_id=user_id,
                organization_id=organization_id,
                role=membership.role,
                app_admin=False,
            ),
            subject_is_publisher_fallback=True,
        )

    async def for_trigger_fire(self, trigger: AgentTrigger) -> AuthContext | None:
        """The creator's current authorization context, or None if they are gone.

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
        if trigger.created_by_user_id is None:
            return None
        membership = await member_repo.get_active(
            self.db,
            organization_id=trigger.organization_id,
            user_id=trigger.created_by_user_id,
        )
        if membership is None:
            return None
        return replace(
            self._context(
                user_id=trigger.created_by_user_id,
                organization_id=trigger.organization_id,
                role=membership.role,
                app_admin=False,
            ),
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

    async def for_workflow_dispatch(self, run: WorkflowRun) -> AuthContext:
        """Who a workflow run's node acts as, checked again at this dispatch.

        Built from the principal pinned at admission, never from a request that no
        longer exists by the time a parked node wakes - and re-checked on every
        dispatch, because that wake can be days later: an account removed from the
        organization or deactivated since it started the run must not keep acting
        through it.

        Mirrors what a request by the same person would get now: every request is
        refused an organization the caller is not an active member of
        (`app.api.deps.get_active_organization`), app admins included, so a
        principal removed from the organization is refused here too, and an active
        member acts with their current role (and `is_app_admin` if they hold it), as
        :meth:`from_request` builds it. A run started with a key is narrowed to that
        key as it stands now, and to the scopes the run was admitted with.

        A run with no principal acts as nobody and is refused. Every route that
        admits a run requires a signed-in subject (`AuthContext.subject_id`), so the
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
        auth = self._context(
            user_id=user_id,
            organization_id=run.organization_id,
            role=member.role,
            app_admin=user.is_app_admin,
        )
        if run.execution_api_key_id is not None:
            try:
                auth = await ApiKeyService(self.db).context_for_key(
                    run.execution_api_key_id, organization_id=run.organization_id
                )
            except AuthenticationError as exc:
                raise PrincipalRevokedError() from exc
            if auth.user_id != user_id:
                raise PrincipalRevokedError()
        if run.key_scopes is not None:
            ceiling = frozenset(Perm(scope) for scope in run.key_scopes if scope in Perm)
            auth = replace(
                auth, key_scopes=ceiling if auth.key_scopes is None else ceiling & auth.key_scopes
            )
        return auth

    async def for_public_surface(
        self,
        *,
        organization_id: UUID,
        publisher_user_id: UUID | None,
        channel_identity_id: UUID | None = None,
    ) -> AuthContext:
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
        if publisher_user_id is not None:
            membership = await member_repo.get_active(
                self.db, organization_id=organization_id, user_id=publisher_user_id
            )
            if membership is not None:
                role = membership.role
        return replace(
            self._context(
                user_id=publisher_user_id,
                organization_id=organization_id,
                role=role,
                app_admin=False,
            ),
            channel_identity_id=channel_identity_id,
            # `user_id` is the publisher standing in for an asker nobody signed in as, so
            # per-user memory must refuse rather than attribute their note to the owner (#788).
            subject_is_publisher_fallback=True,
        )

    async def for_continuation(self, *, organization_id: UUID, user_id: UUID) -> AuthContext | None:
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
        if membership is None and not user.is_app_admin:
            return None
        return self._context(
            user_id=user_id,
            organization_id=organization_id,
            role=membership.role if membership else "",
            app_admin=user.is_app_admin,
        )

    def for_agent_identity(
        self,
        *,
        organization_id: UUID,
        agent_id: UUID,
        channel_identity_id: UUID | None = None,
        grants: Iterable[tuple[ResourceType, UUID, GrantLevel]] = (),
    ) -> AuthContext:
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
        return replace(
            AuthContext.anonymous(organization_id),
            channel_identity_id=channel_identity_id,
            subject_is_publisher_fallback=True,
            principal_agent_id=agent_id,
            agent_grants=frozenset(held),
        )

    @staticmethod
    def _context(
        *, user_id: UUID | None, organization_id: UUID, role: str, app_admin: bool
    ) -> AuthContext:
        """The one place a person's context is built, and `is_app_admin` set.

        `app_admin` is required so each origin states whether it carries the bypass.
        """
        return AuthContext(
            user_id=user_id,
            organization_id=organization_id,
            role=role,
            is_app_admin=app_admin,
        )

    @staticmethod
    def request_facts(
        *,
        user: User,
        admitted: AuthContext,
        impersonator_id: UUID | None,
        deployment_admin_granted: bool,
    ) -> Principal:
        """Facts from this authenticated request; admission, MFA and attribution already ran."""
        if admitted.subject_id != user.id:
            raise AuthenticationError(message="The authenticated user does not match the subject")
        return Principal(
            subject_id=user.id,
            organization_id=admitted.organization_id,
            active_member_role=admitted.role or None,
            account_is_app_admin=user.is_app_admin,
            execution=Execution.REQUEST,
            credential=Credential.SESSION if admitted.api_key_id is None else Credential.API_KEY,
            impersonator_id=impersonator_id,
            key_scopes=admitted.key_scopes,
            deployment_admin_granted=deployment_admin_granted,
        )

    async def direct_job_facts(self, *, organization_id: UUID, user_id: UUID) -> Principal:
        """Current standing for work started by a session, without a presented credential.

        For the direct classification job only. Improvement jobs can have an issuer key
        and resolve it separately; treating those jobs as session-started would lose its ceiling.
        """
        membership = await member_repo.get_active(
            self.db, organization_id=organization_id, user_id=user_id
        )
        user = await user_repo.get_by_id(self.db, user_id)
        return Principal(
            subject_id=user_id,
            organization_id=organization_id,
            active_member_role=membership.role
            if membership is not None and user is not None
            else None,
            account_is_app_admin=user is not None and user.is_app_admin,
            execution=Execution.JOB,
            credential=Credential.NONE,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
