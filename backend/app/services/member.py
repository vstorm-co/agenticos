from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.core.permissions import CUSTOM_ROLE, AuthContext, Perm
from app.db.locks import LockScope, hold_subject
from app.db.models.organization import MembershipSource, OrganizationMember, OrgRole
from app.repositories import (
    agent_trigger_repo,
    api_key_repo,
    audit_log_repo,
    group_repo,
    mcp_connection_repo,
    member_repo,
    oauth_repo,
    onboarding_repo,
    organization_repo,
    resource_grant_repo,
    user_repo,
)
from app.repositories import coding_account as coding_account_repo
from app.repositories import telephony as telephony_repo
from app.services.authz import Action, AuthorizationService, MembershipTarget
from app.services.authz.principals import PrincipalService
from app.services.authz.types import Credential, Execution, Principal, Reason
from app.services.custom_role import label_of, resolve_choice, role_snapshot
from app.services.membership_policy import outranks_role
from app.services.organization import OrganizationService
from app.services.personal_policy import as_themselves
from app.services.room import RoomService


def _requester_principal(
    requester_id: UUID, organization_id: UUID, requester: OrganizationMember | None
) -> Principal:
    return Principal(
        subject_id=requester_id,
        organization_id=organization_id,
        active_member_role=requester.role if requester else None,
        role_perms=requester.role_perms if requester and requester.role == CUSTOM_ROLE else None,
        custom_role_id=requester.custom_role_id
        if requester and requester.role == CUSTOM_ROLE
        else None,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )


async def end_membership(
    db: AsyncSession, membership: OrganizationMember, *, actor_user_id: UUID | None
) -> None:
    """Remove a membership and every credential and share that acted through it.

    Keys and connected apps are revoked with it, in the same transaction. Left
    active, a missing membership only refused them for now - inviting the person
    back would have woken every old key, and any copy of one, under the new role.
    Grants made to the person directly go too, as their group memberships do: a
    widget, page or channel a departed publisher left behind lends only what a
    Viewer has, and a grant still naming them would lend more.
    Rooms go the same way: inviting them back must not reopen a private room.
    Each key's revocation is audited as `actor_user_id` removing its holder; `None`
    when no person did, as for a directory or Discord sync.
    """
    at = datetime.now(UTC)
    organization_id, user_id = membership.organization_id, membership.user_id
    # The unused-key policy takes this lock before it locks the member's key rows.
    await hold_subject(db, LockScope.HOUSEKEEPING_PER_ORGANIZATION, organization_id)
    await member_repo.get(db, organization_id=organization_id, user_id=user_id, for_update=True)
    await group_repo.delete_memberships_in_org(db, organization_id=organization_id, user_id=user_id)
    await resource_grant_repo.revoke_for_member(
        db, organization_id=organization_id, user_id=user_id
    )
    await RoomService(db).leave_organization(organization_id, user_id)
    await oauth_repo.revoke_grants_for_member(
        db, organization_id=organization_id, user_id=user_id, at=at
    )
    revoked = await api_key_repo.revoke_for_member(
        db, organization_id=organization_id, user_id=user_id, at=at
    )
    from app.services.sandbox_workspace import SandboxWorkspaceService

    await SandboxWorkspaceService(db).purge_personal_coding(
        organization_id=organization_id,
        user_id=user_id,
    )
    await coding_account_repo.delete_for_member(
        db, organization_id=organization_id, user_id=user_id
    )
    await mcp_connection_repo.delete_accounts_for_member(
        db, organization_id=organization_id, user_id=user_id
    )
    await agent_trigger_repo.revoke_member_authority(
        db, organization_id=organization_id, user_id=user_id
    )
    await telephony_repo.delete_member_contact(db, organization_id=organization_id, user_id=user_id)
    from app.services.subscription_accounts import queue_wipe

    await queue_wipe(db, organization_id, [user_id])
    await member_repo.delete(db, membership)
    # The editor keeps what they could always do on the leaver's pages; only the owner's
    # standing consent to their republishes goes with the owner.
    await resource_grant_repo.lower_edit_data(
        db, organization_id=organization_id, owner_user_id=user_id
    )
    from app.services.api_key import ApiKeyService

    await ApiKeyService(db).audit_member_removed(revoked, actor_user_id=actor_user_id)


class MemberService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_for_org(
        self,
        ctx: AuthContext,
        *,
        skip: int = 0,
        limit: int = 100,
        include_mfa: bool = False,
        include_activity: bool = False,
    ) -> tuple[
        list[
            tuple[
                OrganizationMember,
                str,
                str | None,
                str | None,
                int | None,
                bool,
                datetime | None,
                datetime | None,
                bool,
                bool | None,
                datetime | None,
            ]
        ],
        int,
    ]:
        """List members with their joined user info and whether the caller may
        change each one's role. Any org member may list.

        Each member's last audited action is read only with `include_activity`,
        which the caller sets for someone who may read the audit log; otherwise
        it is `None` for every row.
        """
        organization_id = ctx.organization_id
        # Path-org app admins hold `members:view` via bypass without a membership
        # row (F-208); refuse everyone else the same way a missing org reads.
        if not PrincipalService.holds(ctx, Perm.MEMBERS_VIEW):
            raise NotFoundError(
                message="Organization not found", details={"org_id": str(organization_id)}
            )

        rows = await member_repo.list_for_org(self.db, organization_id, skip=skip, limit=limit)
        total = await member_repo.count_for_org(self.db, organization_id)
        # Whether the requester may change each member's role, decided here rather
        # than in the client: the rule is catalog-derived (`outranks`), so
        # a client reimplementing it would drift, and a selector offered on a row
        # the server then refuses is a control whose only result is a 403 (#700).
        # Match `change_role`: `PrincipalService.holds(ctx, roles:manage)` (bypass included) and the
        # same ceiling the engine uses for app admins (owner's assignable set).
        may_manage = PrincipalService.holds(ctx, Perm.ROLES_MANAGE)
        ceiling = OrgRole.OWNER.value if PrincipalService.app_admin_bypass_for(ctx) else ctx.role
        activity = (
            await audit_log_repo.latest_member_actions(
                self.db, organization_id=organization_id, user_ids=[row[0].user_id for row in rows]
            )
            if include_activity
            else {}
        )
        accounts = {
            user.id: user
            for user in await user_repo.get_by_ids(self.db, [row[0].user_id for row in rows])
        }
        members = []
        for row in rows:
            member = row[0]
            account = accounts.get(member.user_id)
            members.append(
                (
                    *row,
                    account.is_app_admin if account else False,
                    onboarding_repo.effective_completed_at(
                        member, account.onboarding_completed_at if account else None
                    ),
                    activity.get(member.user_id),
                    may_manage
                    and outranks_role(
                        ceiling,
                        member.role,
                        member.role_perms if member.role == CUSTOM_ROLE else None,
                    ),
                    (account.totp_secret is not None)
                    if include_mfa and account is not None
                    else None,
                    account.oidc_mfa_verified_at if include_mfa and account is not None else None,
                )
            )
        return members, total

    async def change_role(
        self,
        organization_id: UUID,
        target_user_id: UUID,
        new_role: str,
        ctx: AuthContext,
        *,
        custom_role_id: UUID | None = None,
    ) -> tuple[OrganizationMember, str, str | None, str | None, int | None, bool, datetime | None]:
        """Change a member's role.

        Rules:
        - The requester needs `roles:manage`.
        - They may only touch a member their own role strictly outranks, and only
          assign a role their own strictly outranks - both
          :func:`app.core.permissions.outranks`. So no requester hands out
          `owner` or promotes a peer to their own level, and no Admin demotes a
          peer Admin (the same authority `remove` refuses to let one Admin take).
        - OWNER cannot be demoted via this method (use transfer_ownership).
        - A directory-managed membership becomes a manual one: the role an
          administrator chose outlives the next directory sign-in, which only
          rewrites roles the directory set itself (#1773).
        - A custom role (`custom` with `custom_role_id`) is given only by a person
          acting `in_person` - not through an API key or under impersonation.
        """
        requester = await member_repo.get(
            self.db, organization_id=organization_id, user_id=ctx.subject_id
        )
        authz = AuthorizationService(self.db)
        principal = PrincipalService.context_facts(ctx)
        # `roles:manage`, not `members:manage`: assigning a role is deciding
        # what someone may do, which is a different entitlement from adding and
        # removing people. The built-in roles hold both, so nothing changes for
        # them - but a custom role (Phase 2) must be able to take one without
        # the other.
        probe = authz.decide(
            principal,
            Action.MEMBER_CHANGE_ROLE,
            MembershipTarget(
                organization_id=organization_id, target_role="viewer", new_role=new_role
            ),
        )
        if not probe.allowed and probe.reason is Reason.MISSING_PERMISSION:
            raise AuthorizationError(message="You cannot change member roles")

        # Locked for the rest of this transaction: the role checked below is the
        # one being replaced. Without the lock an Owner could promote this target
        # between the check and the write, and this update would overwrite the
        # promotion with a role the requester no longer outranks (#700).
        target = await member_repo.get(
            self.db, organization_id=organization_id, user_id=target_user_id, for_update=True
        )
        if not target:
            raise NotFoundError(
                message="Member not found", details={"user_id": str(target_user_id)}
            )

        choice = await resolve_choice(
            self.db, organization_id=organization_id, role=new_role, custom_role_id=custom_role_id
        )
        if choice.custom_role_id is not None and not as_themselves(ctx):
            raise AuthorizationError(
                message="Custom roles are given by a signed-in person in their own name",
                details={"authentication": "session_required"},
            )
        decision = authz.decide(
            principal,
            Action.MEMBER_CHANGE_ROLE,
            MembershipTarget(
                organization_id=organization_id,
                target_role=target.role,
                target_perms=target.role_perms if target.role == CUSTOM_ROLE else None,
                new_role=choice.role,
                offered_perms=tuple(choice.perms.items()),
            ),
        )
        if not decision.allowed:
            if decision.reason is Reason.TARGET_IS_OWNER:
                raise BadRequestError(message="Use transfer-ownership to change the Owner role")
            if decision.reason is Reason.MISSING_PERMISSION:
                raise AuthorizationError(message="You cannot change member roles")
            if decision.reason is Reason.ROLE_CEILING:
                ceiling_role = (
                    requester.role
                    if requester is not None
                    else (OrgRole.OWNER.value if PrincipalService.app_admin_bypass_for(ctx) else "")
                )
                if not outranks_role(
                    ceiling_role,
                    target.role,
                    target.role_perms if target.role == CUSTOM_ROLE else None,
                ):
                    raise AuthorizationError(
                        message="You cannot change the role of a member your own does not outrank",
                        details={"target_role": target.role},
                    )
                raise AuthorizationError(
                    message="You cannot assign a role your own does not outrank",
                    details={"role": new_role},
                )
            raise AuthorizationError(message="You cannot change member roles")

        previous_role = label_of(target)
        previous_source = target.source
        updated = await member_repo.update_role(
            self.db,
            target,
            role=choice.role,
            custom_role_id=choice.custom_role_id,
            source=MembershipSource.MANUAL,
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=organization_id,
            action="member.role_changed",
            target_type="member",
            target_id=str(target_user_id),
            details={
                "from": previous_role,
                "to": choice.label,
                "custom_role_id": str(choice.custom_role_id) if choice.custom_role_id else None,
                "source_was": previous_source,
            },
        )
        user = await user_repo.get_by_id(self.db, updated.user_id)
        email = user.email if user else ""
        full_name = user.full_name if user else None
        avatar_url = user.avatar_url if user else None
        avatar_color = user.avatar_color if user else None
        is_app_admin = user.is_app_admin if user else False
        completed_at = onboarding_repo.effective_completed_at(
            updated, user.onboarding_completed_at if user else None
        )
        return updated, email, full_name, avatar_url, avatar_color, is_app_admin, completed_at

    async def remove(
        self,
        organization_id: UUID,
        target_user_id: UUID,
        ctx: AuthContext,
    ) -> None:
        """Remove a member from the org.

        Rules:
        - OWNER or ADMIN may remove members.
        - ADMIN cannot remove another ADMIN or OWNER.
        - Last OWNER cannot be removed.
        """
        # Account deletion locks this user before relying on the other owners.
        # Read the requester's membership under that same fence so they cannot
        # delete their account and remove its last peer in parallel.
        await user_repo.hold_key_share(self.db, [ctx.subject_id])
        await member_repo.get(self.db, organization_id=organization_id, user_id=ctx.subject_id)
        authz = AuthorizationService(self.db)
        principal = PrincipalService.context_facts(ctx)
        probe = authz.decide(
            principal,
            Action.MEMBER_REMOVE,
            MembershipTarget(organization_id=organization_id, target_role="viewer", owner_count=0),
        )
        if not probe.allowed and probe.reason is Reason.MISSING_PERMISSION:
            raise AuthorizationError(message="You cannot remove members")

        # Locked for the same reason `change_role` locks (#700).
        target = await member_repo.get(
            self.db, organization_id=organization_id, user_id=target_user_id, for_update=True
        )
        if not target:
            raise NotFoundError(
                message="Member not found", details={"user_id": str(target_user_id)}
            )

        owners = (
            await self._count_owners(organization_id) if target.role == OrgRole.OWNER.value else 0
        )
        decision = authz.decide(
            principal,
            Action.MEMBER_REMOVE,
            MembershipTarget(
                organization_id=organization_id,
                target_role=target.role,
                target_perms=target.role_perms if target.role == CUSTOM_ROLE else None,
                owner_count=owners,
            ),
        )
        if not decision.allowed:
            if decision.reason is Reason.MISSING_PERMISSION:
                raise AuthorizationError(message="You cannot remove members")
            if decision.reason is Reason.LAST_OWNER:
                raise BadRequestError(
                    message="Cannot remove the last Owner. Transfer ownership first."
                )
            if decision.reason is Reason.TARGET_IS_OWNER:
                raise AuthorizationError(message="Only an Owner can remove another Owner")
            raise AuthorizationError(
                message="You cannot remove a member your own role does not outrank",
                details={"target_role": target.role},
            )

        removed_role = role_snapshot(target)
        await end_membership(self.db, target, actor_user_id=ctx.subject_id)
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=organization_id,
            action="member.removed",
            target_type="member",
            target_id=str(target_user_id),
            details=removed_role,
        )

    async def leave(self, organization_id: UUID, requester_id: UUID) -> None:
        """Current user leaves the org.

        OWNER must transfer ownership first (unless they are the last member - then delete org).
        """
        membership = await member_repo.get(
            self.db, organization_id=organization_id, user_id=requester_id
        )
        if not membership:
            raise NotFoundError(
                message="Organization not found", details={"org_id": str(organization_id)}
            )

        total = await member_repo.count_for_org(self.db, organization_id)
        decision = AuthorizationService(self.db).decide(
            _requester_principal(requester_id, organization_id, membership),
            Action.MEMBER_LEAVE,
            MembershipTarget(organization_id=organization_id, member_count=total),
        )
        if not decision.allowed:
            if decision.reason in (Reason.NO_ACTIVE_MEMBER, Reason.NOT_ADMITTED):
                raise NotFoundError(
                    message="Organization not found", details={"org_id": str(organization_id)}
                )
            raise BadRequestError(message="Transfer ownership before leaving the organization")

        await end_membership(self.db, membership, actor_user_id=requester_id)

    async def transfer_ownership(
        self,
        organization_id: UUID,
        new_owner_user_id: UUID,
        ctx: AuthContext,
    ) -> None:
        """Transfer OWNER role to another member.

        Only the current OWNER may call this.

        The deployment's ceiling on organizations owned per account is checked
        against the *new* owner, because this is a transition into the counted state
        and a ceiling enforced on `OrganizationService.create` alone is one an
        account at its limit walks past by being handed somebody else's
        organization.

        Raises:
            AuthorizationError: The requester is not the Owner.
            BadRequestError: The requester named themselves, the new owner's
                account is disabled, or the new owner already owns as many
                organizations as the deployment allows.
            NotFoundError: The named user is not a member of this organization.
        """
        requester = await member_repo.get(
            self.db, organization_id=organization_id, user_id=ctx.subject_id
        )
        decision = AuthorizationService(self.db).decide(
            PrincipalService.context_facts(ctx),
            Action.MEMBER_TRANSFER,
            MembershipTarget(organization_id=organization_id),
        )
        if not decision.allowed:
            raise AuthorizationError(message="Only the Owner can transfer ownership")

        if new_owner_user_id == ctx.subject_id:
            raise BadRequestError(message="Cannot transfer ownership to yourself")

        # A personal organization is 1:1 with its creator; handing it to another
        # member leaves it owned by someone who is not the creator, which
        # `UserService._release_owned_rows` excludes from its ownerless-org guard -
        # so deleting that member would orphan it (#1136).
        org = await organization_repo.get_by_id(self.db, organization_id)
        if org is not None and org.is_personal:
            raise BadRequestError(message="A personal organization cannot change owner")

        # Serialize with account deletion: deleting a user takes FOR UPDATE on
        # their row (#1115). Promoting them here without conflicting with that lock
        # could hand ownership to a membership the deletion cascade is about to
        # remove, leaving the org with no owner (#1136). Locking the incoming
        # owner's row makes a transfer that races their deletion wait, then find
        # them gone at the membership check below.
        account = await user_repo.get_by_id_for_update(self.db, new_owner_user_id)

        new_owner = await member_repo.get(
            self.db, organization_id=organization_id, user_id=new_owner_user_id
        )
        if not new_owner:
            raise NotFoundError(
                message="Target user is not a member of this organization",
                details={"user_id": str(new_owner_user_id)},
            )
        # The member list shows disabled accounts too; an owner who cannot sign in
        # leaves nobody able to administer the organization or hand it back.
        if account is None or not account.is_active:
            raise BadRequestError(message="A disabled account cannot become the owner")

        await OrganizationService(self.db).refuse_past_the_ceiling(new_owner_user_id, transfer=True)
        # Engine admits only the current owner membership; demote that row always.
        if requester is None:
            raise AuthorizationError(message="Only the Owner can transfer ownership")
        await member_repo.update_role(self.db, requester, role=OrgRole.ADMIN.value)
        # Manual as well as owner: the directory sync never touches an owner, and
        # a membership it made must not read as one it still maintains.
        await member_repo.update_role(
            self.db, new_owner, role=OrgRole.OWNER.value, source=MembershipSource.MANUAL
        )
        await RoomService(self.db).hand_over_global(
            organization_id, from_user_id=ctx.subject_id, to_user_id=new_owner_user_id
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=organization_id,
            action="organization.ownership_transferred",
            target_type="member",
            target_id=str(new_owner_user_id),
            details={"from_user_id": str(ctx.subject_id), "to_user_id": str(new_owner_user_id)},
        )

    async def _count_owners(self, organization_id: UUID) -> int:
        result = await self.db.execute(
            select(func.count(OrganizationMember.id)).where(
                OrganizationMember.organization_id == organization_id,
                OrganizationMember.role == OrgRole.OWNER.value,
            )
        )
        return result.scalar() or 0
