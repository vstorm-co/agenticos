import logging
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.config import settings
from app.core.exceptions import (
    AlreadyExistsError,
    AuthenticationError,
    AuthorizationError,
    BadRequestError,
    NotFoundError,
    PaymentRequiredError,
)
from app.core.permissions import CUSTOM_ROLE
from app.db.models.organization import (
    Invitation,
    InvitationStatus,
    Organization,
)
from app.repositories import invitation_repo, member_repo, organization_repo, user_repo
from app.schemas.organization import ReceivedInvitation, StagedInvitationPreview
from app.services.authz import Action, AuthorizationService, MembershipTarget
from app.services.authz.personal_policy import as_themselves
from app.services.authz.principals import PrincipalService
from app.services.authz.types import Principal, Reason
from app.services.custom_role import RoleChoice, label_of, resolve_choice, role_snapshot
from app.services.deployment_settings import DeploymentSettingsService
from app.services.email.service import get_email_service
from app.services.invitation_admission import admits_anyone
from app.services.mfa import require_organization_session
from app.services.proactive import ProactiveService
from app.services.room import RoomService
from app.services.session import SessionService

logger = logging.getLogger(__name__)

WRONG_ACCOUNT = "INVITATION_WRONG_ACCOUNT"
"""The signed-in account is not the one the invitation admits; signing in as another may be."""


# Why an invitation no longer admits anybody, by the status it was left in. A
# declined invitation reads to its holder the way a withdrawn one does.
_SPENT_CODES: dict[str, str] = {
    InvitationStatus.ACCEPTED.value: "INVITATION_ALREADY_USED",
    InvitationStatus.EXPIRED.value: "INVITATION_EXPIRED",
}


def masked_email(address: str) -> str:
    """`j***@acme.com`: enough for the invitee to recognise their address, not to learn another's."""
    local, _, domain = address.partition("@")
    return f"{local[:1]}***@{domain}"


class InvitationService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def received(
        self, user_id: UUID, session_id: UUID | None = None, *, skip: int = 0, limit: int = 50
    ) -> list[ReceivedInvitation]:
        rows = await self._received_rows(user_id, session_id=session_id, skip=skip, limit=limit)
        return [
            ReceivedInvitation(
                id=invite.id,
                organization_id=organization.id,
                organization_name=organization.name,
                organization_has_avatar=bool(organization.avatar_url),
                organization_avatar_color=organization.avatar_color,
                role=invite.role,
                custom_role_name=label_of(invite) if invite.role == CUSTOM_ROLE else None,
                expires_at=invite.expires_at,
            )
            for invite, organization in rows
        ]

    async def _received_rows(
        self,
        user_id: UUID,
        *,
        session_id: UUID | None = None,
        skip: int = 0,
        limit: int = 50,
        invitation_id: UUID | None = None,
    ) -> list[tuple[Invitation, Organization]]:
        person = await user_repo.get_by_id(self.db, user_id)
        if person is None:
            raise NotFoundError(message="User not found", details={"user_id": user_id})
        if not await SessionService(self.db).has_mailbox_proof(user_id, person.email, session_id):
            return []
        return await invitation_repo.received(
            self.db,
            email=person.email,
            user_id=user_id,
            skip=skip,
            limit=limit,
            invitation_id=invitation_id,
        )

    async def received_avatar(
        self, invitation_id: UUID, user_id: UUID, session_id: UUID | None = None
    ) -> str:
        """An active addressed invitation grants its recipient a preview of the org logo."""
        rows = await self._received_rows(
            user_id, session_id=session_id, invitation_id=invitation_id, limit=1
        )
        for invite, organization in rows:
            if invite.id == invitation_id and organization.avatar_url:
                return organization.avatar_url
        raise NotFoundError(
            message="Invitation avatar not found", details={"invitation_id": invitation_id}
        )

    async def accept_received(
        self, invitation_id: UUID, user_id: UUID, session_id: UUID | None = None
    ) -> Invitation:
        person = await user_repo.get_by_id(self.db, user_id)
        invite = await invitation_repo.get_by_id(self.db, invitation_id)
        if (
            person is None
            or not await SessionService(self.db).has_mailbox_proof(
                user_id, person.email, session_id
            )
            or invite is None
            or invite.email is None
            or invite.email.lower() != person.email.lower()
        ):
            raise NotFoundError(
                message="Invitation not found", details={"invitation_id": invitation_id}
            )
        # The existing acceptance locks and revalidates status, expiry and the
        # account's current address before creating membership atomically.
        return await self.accept(invite.token, accepting_user_id=user_id)

    async def _offerable(
        self,
        ctx: Principal,
        organization_id: UUID,
        role: str,
        custom_role_id: UUID | None,
    ) -> RoleChoice:
        """The role an invitation may offer: one the requester strictly outranks,
        and a custom role only from Owner or Admin acting in their own name."""
        choice = await resolve_choice(
            self.db, organization_id=organization_id, role=role, custom_role_id=custom_role_id
        )
        if choice.custom_role_id is not None and not as_themselves(ctx):
            raise AuthorizationError(
                message="Custom roles are given by a signed-in person in their own name",
                details={"authentication": "session_required"},
            )
        decision = AuthorizationService(self.db).decide(
            ctx,
            Action.MEMBER_INVITE,
            MembershipTarget(
                organization_id=organization_id,
                offered_role=choice.role,
                offered_perms=tuple(choice.perms.items()),
            ),
        )
        if not decision.allowed:
            if decision.reason is Reason.MISSING_PERMISSION:
                raise AuthorizationError(message="Only Owner or Admin can invite members")
            raise AuthorizationError(
                message="You cannot invite as a role your own does not outrank",
                details={"role": role},
            )
        return choice

    async def invite(
        self,
        organization_id: UUID,
        email: str,
        role: str,
        ctx: Principal,
        *,
        custom_role_id: UUID | None = None,
    ) -> tuple[Invitation, bool]:
        """Create the invitation, and say whether the email carrying it went out.

        The second half of that answer used to be thrown away, and the caller then
        told the inviter their invitation had been sent. On a deployment with no
        `SMTP_*` configured - which is every deployment on its first day - that
        sentence was false and there was nothing else on screen: no address had
        been mailed, and the one copy of the link had just been discarded (#1484).

        So delivery is reported rather than logged. `False` covers a provider that
        refused the message and one that raised on the way; the difference matters
        to whoever reads the log line beside it, and not at all to the person
        looking at the dialog, who needs the link either way.
        """
        choice = await self._offerable(ctx, organization_id, role, custom_role_id)

        normalized_email = email.lower()

        existing_user = await user_repo.get_by_email(self.db, normalized_email)
        if existing_user:
            existing_membership = await member_repo.get(
                self.db, organization_id=organization_id, user_id=existing_user.id
            )
            if existing_membership:
                raise AlreadyExistsError(
                    message="User is already a member of this organization",
                    details={"email": normalized_email},
                )

        pending = await invitation_repo.get_pending_for_org_email(
            self.db, organization_id=organization_id, email=normalized_email
        )
        if pending:
            raise AlreadyExistsError(
                message="A pending invitation already exists for this email",
                details={"email": normalized_email},
            )

        invite = await invitation_repo.create(
            self.db,
            organization_id=organization_id,
            email=normalized_email,
            role=choice.role,
            custom_role_id=choice.custom_role_id,
            invited_by_user_id=ctx.subject_id,
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=organization_id,
            action="invitation.created",
            target_type="invitation",
            target_id=str(invite.id),
            details={"email": normalized_email, **role_snapshot(invite)},
        )
        delivered = False
        try:
            org = await organization_repo.get_by_id(self.db, organization_id)
            requester_user = await user_repo.get_by_id(self.db, ctx.subject_id)
            frontend = settings.FRONTEND_URL.rstrip("/")
            accept_url = f"{frontend}/invitations/{invite.token}"
            email_service = get_email_service()
            result = await email_service.send_invitation(
                to=normalized_email,
                inviter_name=(requester_user.full_name or requester_user.email)
                if requester_user
                else "A team member",
                org_name=org.name if org else "the organization",
                role=invite.role,
                custom_role_name=label_of(invite) if invite.role == CUSTOM_ROLE else None,
                expires_at=invite.expires_at,
                accept_url=accept_url,
                app_name=await DeploymentSettingsService(self.db).effective_app_name(),
            )
            # Both halves. `accepted` alone is true of the log provider, which
            # writes to stdout and sends nothing - so a development deployment
            # would have claimed to email an address it never touched.
            delivered = result.accepted and email_service.delivers
        except Exception:
            # Still not raised: the invitation is a row and it exists, so failing
            # the request would leave a pending invitation nobody was told about.
            # What changed is that the caller now learns it, rather than only the
            # log doing.
            logger.exception("email_invitation_failed")
        return invite, delivered

    async def create_link(
        self,
        organization_id: UUID,
        role: str,
        ctx: Principal,
        *,
        custom_role_id: UUID | None = None,
        max_uses: int | None = None,
        email_domain: str | None = None,
    ) -> Invitation:
        """A shareable link that admits whoever holds it, up to its limits.

        The same permission and the same role ceiling as an email invitation: an
        Admin cannot mint a link that grants more than an Admin may invite, or
        the link would be a way around the ceiling rather than a convenience.

        Args:
            max_uses: How many people it admits; None is unlimited.
            email_domain: Restrict to addresses at this domain. An unlimited
                link with no domain is defensible only when the URL itself is
                treated as a secret, which a link pasted into a channel is not.
        """
        choice = await self._offerable(ctx, organization_id, role, custom_role_id)

        invite = await invitation_repo.create(
            self.db,
            organization_id=organization_id,
            email=None,
            role=choice.role,
            custom_role_id=choice.custom_role_id,
            invited_by_user_id=ctx.subject_id,
            max_uses=max_uses,
            email_domain=(email_domain or "").lstrip("@").lower() or None,
        )
        await record_audit(
            self.db,
            actor_user_id=ctx.subject_id,
            organization_id=organization_id,
            action="invitation.link_created",
            target_type="invitation",
            target_id=str(invite.id),
            details={
                **role_snapshot(invite),
                "max_uses": max_uses,
                "email_domain": invite.email_domain,
            },
        )
        return invite

    async def list_for_org(
        self,
        organization_id: UUID,
        ctx: Principal,
        *,
        status: str | None = None,
        skip: int = 0,
        limit: int = 100,
    ):
        from app.services.authz import InvitationTarget

        if (
            not AuthorizationService()
            .decide(
                ctx,
                Action.INVITATIONS_LIST,
                InvitationTarget(organization_id=organization_id),
            )
            .allowed
        ):
            raise AuthorizationError(message="Only Owner or Admin can view invitations")

        return await invitation_repo.list_for_org(
            self.db, organization_id, status=status, skip=skip, limit=limit
        )

    async def ensure_stageable(self, token: str) -> None:
        """Refuse unless `token` names a live invitation worth staging.

        The gate in front of the server-side exchange (#1414): an invitee follows
        a deep link while signed out, and this is where a forged or dead token is
        turned away before the handle is minted, so the sign-in detour is spent
        only on an invitation that can still be accepted at the end of it.

        One refusal for every failure - unknown, revoked, expired, used up - and
        it names nothing. The caller is unauthenticated and the endpoint is
        public, so distinguishing "expired" from "never existed" would let a
        stranger probe which tokens are real; `admits` answers the same question
        the acceptance will, without the reasons it would otherwise give.
        """
        invite = await invitation_repo.get_by_token(self.db, token)
        if invite is None or not admits_anyone(invite):
            raise NotFoundError(message="Invitation not found or no longer valid")

    async def preview(self, token: str) -> StagedInvitationPreview:
        """Describe a live invitation to whoever holds its staged handle.

        Refuses exactly as `ensure_stageable` does, with one message for every
        reason, because the caller has not signed in yet. The person who issued
        the invitation can hold the handle too, so it only reveals the terms
        of the invitation.
        """
        invite = await invitation_repo.get_by_token(self.db, token)
        if invite is None or not admits_anyone(invite):
            raise NotFoundError(message="Invitation not found or no longer valid")
        organization = await organization_repo.get_by_id(self.db, invite.organization_id)
        if organization is None:
            raise NotFoundError(message="Invitation not found or no longer valid")
        return StagedInvitationPreview(
            organization_name=organization.name,
            organization_avatar_color=organization.avatar_color,
            role=invite.role,
            custom_role_name=label_of(invite) if invite.role == CUSTOM_ROLE else None,
            email=invite.email,
        )

    async def accept(self, token: str, accepting_user_id: UUID) -> Invitation:
        """Join the invitation's organization as `accepting_user_id`.

        Every refusal carries a stable `code`, because the console answers each
        with a different way forward: `INVITATION_ALREADY_MEMBER` opens the
        organization, `INVITATION_WRONG_ACCOUNT` offers to sign in as the invited
        address, `INVITATION_EXPIRED`, `INVITATION_REVOKED`,
        `INVITATION_ALREADY_USED` and `INVITATION_USED_UP` ask for a new link, and
        a 402 waits for a free seat. The caller holds the token and a session, so
        naming the reason discloses nothing the token does not.

        The wrong account is a 403, never a 401: the session is fine, the address
        is not the invited one, and a 401 reads to the console as an expired
        session and signs the person out (#3730).
        """
        # Locked for the rest of the request: the `used_count`/`max_uses` guard
        # below and the increment in `record_use` are a check-then-act, and two
        # accepts of a one-use link arriving together would otherwise both pass
        # (#17).
        invite = await invitation_repo.get_by_token(self.db, token, for_update=True)
        if not invite:
            raise NotFoundError(message="Invitation not found or already used")

        if invite.status != InvitationStatus.PENDING.value:
            # Somebody reopening the email after joining holds a spent invitation
            # to an organization they are in: the way on is that organization.
            await self._refuse_a_member(invite, accepting_user_id)
            raise BadRequestError(
                message="Invitation is no longer valid",
                code=_SPENT_CODES.get(invite.status, "INVITATION_REVOKED"),
                details={"status": invite.status},
            )

        if invite.expires_at and invite.expires_at < datetime.now(UTC):
            # Expired, not revoked: `revoked` records a withdrawal somebody
            # made, and this row timed out with nobody acting on it (#456).
            await invitation_repo.expire(self.db, invite)
            raise BadRequestError(message="Invitation has expired", code="INVITATION_EXPIRED")

        accepting_user = await user_repo.get_by_id(self.db, accepting_user_id)
        if accepting_user is None:
            raise AuthenticationError(message="Sign in to accept this invitation.")

        if invite.email is not None:
            if accepting_user.email.lower() != invite.email:
                # Masked: whoever holds the link may not be the person it names,
                # and the full address of somebody else is not theirs to read.
                raise AuthorizationError(
                    message="This invitation was sent to a different email address.",
                    code=WRONG_ACCOUNT,
                    details={"invited_email": masked_email(invite.email)},
                )
        else:
            # A link. Its guards are its own: how many people it admits, and
            # whose addresses. Checked here rather than at creation because both
            # are questions about the person arriving, not about the link.
            # Counting reservations too, minus this person's own: a use held for
            # somebody who registered under the link is spent, and a use held *for
            # them* must not refuse the acceptance it was reserved for.
            held = [
                address
                for address in invite.reserved_emails
                if address != accepting_user.email.lower()
            ]
            if invite.max_uses is not None and invite.used_count + len(held) >= invite.max_uses:
                raise BadRequestError(
                    message="This invite link has been used up", code="INVITATION_USED_UP"
                )
            if invite.email_domain and not accepting_user.email.lower().endswith(
                f"@{invite.email_domain}"
            ):
                raise AuthorizationError(
                    message=f"This link is only for @{invite.email_domain} addresses.",
                    code=WRONG_ACCOUNT,
                    details={"email_domain": invite.email_domain},
                )
            if invite.email_domain and accepting_user.email_verified_at is None:
                raise AuthenticationError(
                    message=(
                        "Confirm your address first: sign in with a link sent to it, "
                        "then open this invitation again."
                    )
                )

        await self._refuse_a_member(invite, accepting_user_id)
        org = await organization_repo.get_by_id(self.db, invite.organization_id)
        seats_limit = getattr(org, "seats_limit", None) if org is not None else None
        if seats_limit is not None:
            current_count = await member_repo.count_for_org(self.db, invite.organization_id)
            if current_count >= seats_limit:
                raise PaymentRequiredError(
                    message="Seat limit reached - upgrade your plan to add more members",
                    details={"seats_limit": seats_limit, "current": current_count},
                )
        await member_repo.create(
            self.db,
            organization_id=invite.organization_id,
            user_id=accepting_user_id,
            role=invite.role,
            custom_role_id=invite.custom_role_id,
        )
        await RoomService(self.db).join_global(invite.organization_id, accepting_user_id)
        await ProactiveService(self.db).queue_welcome(invite.organization_id, accepting_user_id)
        if invite.email is None:
            # A link stays open for the next person; an email invitation is
            # spent. Marking a link accepted on its first use would make it a
            # one-shot URL that looked like a link.
            #
            # The address releases whatever reservation it made when it registered,
            # in the same step - so the use a registration held becomes the use this
            # acceptance counts rather than a second one.
            await invitation_repo.record_use(self.db, invite, email=accepting_user.email)
        else:
            await invitation_repo.accept(self.db, invite, accepted_by_user_id=accepting_user_id)
        await record_audit(
            self.db,
            actor_user_id=accepting_user_id,
            organization_id=invite.organization_id,
            action="invitation.accepted",
            target_type="invitation",
            target_id=str(invite.id),
            details={**role_snapshot(invite), "link": invite.email is None},
        )
        await record_audit(
            self.db,
            actor_user_id=accepting_user_id,
            organization_id=invite.organization_id,
            action="member.added",
            target_type="member",
            target_id=str(accepting_user_id),
            details={**role_snapshot(invite), "invitation_id": str(invite.id)},
        )
        return invite

    async def _refuse_a_member(self, invite: Invitation, user_id: UUID) -> None:
        """Refuse with the organization itself when `user_id` already belongs to it."""
        existing = await member_repo.get(
            self.db, organization_id=invite.organization_id, user_id=user_id
        )
        if existing is None:
            return
        organization = await organization_repo.get_by_id(self.db, invite.organization_id)
        raise AlreadyExistsError(
            message="You are already a member of this organization",
            code="INVITATION_ALREADY_MEMBER",
            details={
                "organization_id": invite.organization_id,
                "organization_name": organization.name if organization else None,
            },
        )

    async def expire_stale(self) -> int:
        """Mark every PENDING invitation past its expiry as EXPIRED.

        An invitation ordinarily times out by nobody clicking it, so no request
        path can be relied on to write `EXPIRED` - without a schedule the row
        stays `pending` for ever and the pending list keeps offering it. The
        sweep reads across every organization because a schedule has no tenant
        to be scoped to; all it writes is a status the row already promised.

        Returns:
            How many invitations were expired. Zero on the ordinary sweep,
            which is why the flow logs only when it is not.
        """
        return await invitation_repo.expire_stale(self.db)

    async def revoke_by_id(
        self, organization_id: UUID, invitation_id: UUID, ctx: Principal
    ) -> Invitation:
        """Revoke from the members list, addressing the invitation by its id.

        The administrator's half of revoking. They are looking at the list, so
        they have the id, and asking them for the token instead would put a live
        bearer credential in the path of an authenticated request - server logs,
        browser history, and any proxy in between.

        An invitation belonging to another organization is reported as missing
        rather than forbidden, so ids stay unprobeable. The role is checked
        before the status, so a member without `members:manage` is refused
        rather than told what state somebody else's invitation is in.
        """
        invite = await invitation_repo.get_by_id(self.db, invitation_id)
        if not invite or invite.organization_id != organization_id:
            raise NotFoundError(message="Invitation not found")

        from app.services.authz import InvitationTarget

        if (
            not AuthorizationService()
            .decide(
                ctx,
                Action.INVITATIONS_REVOKE,
                InvitationTarget(organization_id=organization_id),
            )
            .allowed
        ):
            raise AuthorizationError(message="Only Owner or Admin can revoke invitations")

        if invite.status != InvitationStatus.PENDING.value:
            raise BadRequestError(
                message="Only pending invitations can be revoked",
                details={"status": invite.status},
            )

        await invitation_repo.revoke(self.db, invite)
        await self._record_revoked(invite, ctx.subject_id)
        return invite

    async def revoke(
        self, token: str, requester_id: UUID, *, mfa_verified: bool = False
    ) -> Invitation:
        """Revoke by token, which is all an invitee has.

        Invitees can revoke their own invitation - not just OWNER/ADMIN. The
        invitation reaches them by email and nothing else about it does: no id,
        no organization. Administrators use :meth:`revoke_by_id` instead.
        """
        invite = await invitation_repo.get_by_token(self.db, token)
        if not invite:
            raise NotFoundError(message="Invitation not found")

        if invite.status != InvitationStatus.PENDING.value:
            raise BadRequestError(
                message="Only pending invitations can be revoked",
                details={"status": invite.status},
            )

        requester = await member_repo.get(
            self.db, organization_id=invite.organization_id, user_id=requester_id
        )
        accepting_user = await user_repo.get_by_id(self.db, requester_id)
        is_own_invite = accepting_user and accepting_user.email.lower() == invite.email
        from app.services.authz import InvitationTarget

        actor = (
            PrincipalService(self.db).for_membership_role(
                user_id=requester_id,
                organization_id=invite.organization_id,
                role=requester.role,
                role_perms=requester.role_perms,
                custom_role_id=(
                    requester.custom_role_id if requester.role == CUSTOM_ROLE else None
                ),
            )
            if requester is not None
            else Principal.anonymous(invite.organization_id)
        )
        if (
            not AuthorizationService()
            .decide(
                actor,
                Action.INVITATIONS_REVOKE,
                InvitationTarget(
                    organization_id=invite.organization_id,
                    invitee_email=invite.email,
                    requester_email=None if accepting_user is None else accepting_user.email,
                ),
            )
            .allowed
        ):
            raise AuthorizationError(message="Only Owner or Admin can revoke invitations")

        if not is_own_invite:
            await require_organization_session(
                self.db, invite.organization_id, verified=mfa_verified
            )

        await invitation_repo.revoke(self.db, invite)
        await self._record_revoked(invite, requester_id)
        return invite

    async def _record_revoked(self, invite: Invitation, requester_id: UUID) -> None:
        await record_audit(
            self.db,
            actor_user_id=requester_id,
            organization_id=invite.organization_id,
            action="invitation.revoked",
            target_type="invitation",
            target_id=str(invite.id),
            details={"email": invite.email, **role_snapshot(invite)},
        )
