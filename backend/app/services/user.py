import asyncio
import contextlib
import logging
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Literal, NamedTuple
from urllib.parse import urlencode
from uuid import UUID

from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import record_audit
from app.core.background import spawn_after_commit
from app.core.config import settings
from app.core.exceptions import (
    AlreadyExistsError,
    AuthenticationError,
    AuthorizationError,
    BadRequestError,
    ConcurrentChangeError,
    ConfigurationError,
    ConflictError,
    EmailConfirmationRequiredError,
    ExternalServiceError,
    NotFoundError,
    RateLimitError,
)
from app.core.field_errors import refused_field
from app.core.matrix_ids import is_localpart
from app.core.security import (
    create_email_change_cancel_token,
    create_email_change_token,
    create_magic_link_token,
    create_password_reset_token,
    get_password_hash,
    read_uuid_claim,
    verify_password,
    verify_special_token,
)
from app.db.locks import (
    LOCK_NOT_AVAILABLE,
    LockScope,
    hold_name,
    try_hold_name,
    try_hold_subject,
)
from app.db.models.organization import Organization
from app.db.models.user import User
from app.db.session import get_db_context
from app.db.updates import writable
from app.repositories import (
    channel_identity_repo,
    conversation_repo,
    invitation_repo,
    knowledge_base_repo,
    member_repo,
    oidc_username_repo,
    organization_repo,
    organization_secret_repo,
    personal_data_repo,
    service_connection_repo,
    session_repo,
    user_repo,
)
from app.schemas.conversation_share import AdminUserList, AdminUserRead
from app.schemas.credential_revocation import RevocationReason
from app.schemas.user import (
    AdminUserDetail,
    AdminUserMembership,
    DeploymentAdminChange,
    UserCreate,
    UserUpdate,
)
from app.services import background_jobs, rate_limit
from app.services.deployment_settings import DeploymentSettingsService
from app.services.email.service import get_email_service
from app.services.email_confirmation import (
    confirmation_required,
    is_held_back,
    require_confirmed_address,
)
from app.services.file_storage import avatar_filename, delete_files_best_effort, get_file_storage
from app.services.generated_media import GeneratedMediaService
from app.services.invitation_admission import admits
from app.services.organization import OrganizationService
from app.services.personal_data import PersonalDataService
from app.services.room import RoomService
from app.services.security_notice import queue_security_notice
from app.services.session import SessionService
from app.services.signup_policy import check_may_register
from app.worker import jobs

if TYPE_CHECKING:
    from app.services.mfa import MfaService
    from app.services.rag.vectorstore import BaseVectorStore

logger = logging.getLogger(__name__)

_ACCOUNT_LOCK_SECONDS = 10.0
"""How long an account deletion's lock phase keeps starting again before refusing."""

_DEADLOCK_DETECTED = "40P01"
"""The SQLSTATE of the statement Postgres aborts to break a deadlock."""

ProofMethod = Literal["sign_in_link", "password_reset", "provider", "operator", "administrator"]
"""How whoever holds an account's address showed it."""


class SignInLinkUse(NamedTuple):
    """A spent sign-in link: whose it was, where it was headed, and whether confirming
    the address with it ended what came before - the password among it."""

    user: User
    return_to: str | None
    password_cleared: bool = False


@dataclass(frozen=True)
class _LockedAccount:
    """What `UserService._lock_account` holds for the rest of a deletion.

    `heirs` are the users a shared organization the account created is handed
    to, locked with it (#1134, #1268). `app_admins` is the deployment's
    app-admin set, locked only for `admin_delete` (#1208), and empty otherwise.
    """

    user: User
    heirs: frozenset[UUID]
    app_admins: tuple[UUID, ...]


# A real bcrypt hash of a value nobody holds, computed once at import. An
# address with no account is verified against this rather than short-circuited,
# so an unknown address costs the same ~170ms as a known one and the timing no
# longer says which addresses have accounts (#947).
_DUMMY_HASH = get_password_hash(secrets.token_urlsafe(32))

_EMAIL_CHANGE_LIMIT = rate_limit.Limit(attempts=3, window_seconds=3600)
"""How many *distinct* addresses one account may ask to move to, per hour.

Asking again for the address already staged sends nothing and is not counted,
so this bounds the mail a single account can cause rather than the times a
profile form may be saved. `PATCH /users/me` is a console route and console
routes are unmetered, registration is open by default, and the destination is
the caller's to name - so without a bound here one account can send this
deployment's verification mail to any inbox it likes, repeatedly (#1772)."""


async def _welcome_email(
    user_id: UUID, email: str, name: str, login_url: str, app_name: str
) -> None:
    try:
        await get_email_service().send_welcome(
            to=email, name=name, login_url=login_url, app_name=app_name
        )
    except Exception:
        logger.exception("welcome_email_failed", extra={"user_id": str(user_id)})


async def _sign_in_link_email(
    user_id: UUID, email: str, name: str, login_url: str, app_name: str
) -> None:
    try:
        await get_email_service().send_welcome(
            to=email, name=name, login_url=login_url, app_name=app_name
        )
    except Exception:
        logger.exception("magic_link_email_failed", extra={"user_id": str(user_id)})


@dataclass(frozen=True)
class OAuthAccount:
    """The authenticated account and whether this request created it."""

    user: User
    is_new_user: bool


class UserService:
    def __init__(self, db: AsyncSession, vector_store: BaseVectorStore | None = None):
        self.db = db
        # Only the account-teardown path drops a departing user's vector tables.
        # A caller may inject the store (the delete route, a test on its own
        # engine); when none is given the teardown builds one on the process's
        # shared vector pool, so every delete path cleans up and no other route
        # pays for a store it never touches (#1131).
        self._vector_store = vector_store

    async def _queue_welcome(self, user: User) -> None:
        try:
            app_name = await DeploymentSettingsService(self.db).effective_app_name()
            spawn_after_commit(
                self.db,
                _welcome_email(
                    user.id,
                    user.email,
                    user.full_name or user.email,
                    settings.FRONTEND_URL.rstrip("/") + "/login",
                    app_name,
                ),
                name="welcome-email",
            )
        except Exception:
            logger.exception("welcome_email_failed", extra={"user_id": str(user.id)})

    async def _is_first_user(self) -> bool:
        return await user_repo.claim_first_account(self.db)

    async def get_by_id(self, user_id: UUID, *, for_update: bool = False) -> User:
        user = (
            await user_repo.get_by_id_for_no_key_update(self.db, user_id)
            if for_update
            else await user_repo.get_by_id(self.db, user_id)
        )
        if not user:
            raise NotFoundError(
                message="User not found",
                details={"user_id": user_id},
            )
        return user

    async def get_by_email(self, email: str) -> User | None:
        return await user_repo.get_by_email(self.db, email)

    async def get_multi(
        self,
        *,
        skip: int = 0,
        limit: int = 100,
    ) -> list[User]:
        return await user_repo.get_multi(self.db, skip=skip, limit=limit)

    async def delete_non_admins(self) -> int:
        """Delete every non-admin user, reconciling each as single deletion does.

        Not a bulk `DELETE users`: every account has a personal org whose
        `created_by_user_id` FK is RESTRICT, so a bulk delete 500s on the first
        row (#1124). Each goes through `delete`, which runs `_release_owned_rows`
        - purging the personal org, promoting private secrets, handing off or
        refusing owned orgs - the same reconciliation `DELETE /users/{id}` uses.

        `is_app_admin` is rechecked under the row lock, not just filtered by the
        list: a `create-app-admin` that promotes a listed account before this loop
        reaches it would otherwise have it deleted despite the command's promise
        to keep admins, since `delete` does not re-read the flag (#1139). The
        row lock is the deletion's own (`_lock_account`), not one taken before
        it: a user row held across that lock phase is one it cannot let go of
        while it waits for the organization (#2682).

        What each account's lock phase took stays held to the end of this one
        transaction, a skipped admin's included: the rows of the accounts already
        deleted, which a write referencing one waits for and then fails on, and
        every connection each person created, in any organization, held
        `FOR NO KEY UPDATE` - a settings PATCH, an edit, a deletion or a purge
        reaching one waits for the batch to commit. A later account's phase waits
        for its own connections holding all of that, so a writer holding one of
        them while waiting for an account already deleted closes a cycle, which
        Postgres breaks by failing one of the two.

        An account `_lock_account` still finds busy when it gives up - a user row,
        a connection the person created, a name or the personal-data scope held by
        another writer - raises `ConcurrentChangeError` out of the batch rather
        than being skipped: the batch is one transaction, so nothing is deleted
        and the command can be run again, where skipping would leave that account
        beside the sample users `seed --clear` goes on to create.
        """
        removed = 0
        for candidate in await user_repo.list_non_admins(self.db):
            try:
                locked = await self._lock_account(candidate.id)
            except NotFoundError:
                continue
            if locked.user.is_app_admin:
                continue
            await self._delete_locked(locked)
            removed += 1
        return removed

    async def has_any(self) -> bool:
        return await user_repo.has_any(self.db)

    async def admin_detail(self, user_id: UUID) -> AdminUserDetail:
        """Where this person has access, when they were last here, what is open.

        Four reads rather than one because they are three tables and two
        questions, and they are here rather than in the drawer because a client
        assembling them would make as many round trips to answer one question -
        and would have to know that "no sessions ever" and "no sessions now" are
        different answers.

        **Two scopes, not one.** Where somebody was last seen is a fact about
        every session they have ever had; how many are open is a fact about the
        ones still usable. Reading both off the open set answered "Never signed
        in" for anybody who had signed out - which is most accounts most of the
        time, and the opposite of the truth on the field this drawer exists for
        (#1256).

        The user is fetched first so an unknown id is a 404 rather than an empty
        detail about nobody.
        """
        await self.get_by_id(user_id)
        memberships = await organization_repo.list_for_user(self.db, user_id)
        # `limit=1` because the query is ordered most-recently-used first and the
        # head is the whole answer. Nothing prunes this table - every refresh
        # deactivates a row and inserts another - so a year-old account has
        # thousands of rows and reading them all to look at one grows without
        # bound.
        last_used = await session_repo.get_user_sessions(self.db, user_id, open_only=False, limit=1)
        open_sessions = await session_repo.get_user_sessions(self.db, user_id, open_only=True)
        return AdminUserDetail(
            memberships=[
                AdminUserMembership(
                    organization_id=organization.id,
                    name=organization.name,
                    slug=organization.slug,
                    is_personal=organization.is_personal,
                    role=role,
                )
                for organization, role in memberships
            ],
            last_seen_at=last_used[0].last_used_at if last_used else None,
            active_sessions=len(open_sessions),
            # Of the open ones: it is read beside their count, and "newest
            # session August" under "0 open sessions" is a sentence about
            # nothing.
            newest_session_at=max((s.created_at for s in open_sessions), default=None),
        )

    async def admin_list_with_counts(
        self,
        *,
        skip: int = 0,
        limit: int = 50,
        search: str | None = None,
        sort_by: str = "created_at",
        sort_dir: str = "desc",
    ) -> AdminUserList:
        rows, total = await user_repo.admin_list_with_counts(
            self.db,
            skip=skip,
            limit=limit,
            search=search,
            sort_by=sort_by,
            sort_dir=sort_dir,
        )
        activity = await session_repo.admin_activity_for(self.db, [user.id for user, _ in rows])
        items = []
        for user, conv_count in rows:
            last_seen, sessions = activity.get(user.id, (None, 0))
            items.append(
                AdminUserRead(
                    id=user.id,
                    email=user.email,
                    full_name=user.full_name,
                    is_active=user.is_active,
                    is_app_admin=user.is_app_admin,
                    avatar_url=user.avatar_url,
                    avatar_color=user.avatar_color,
                    email_verified_at=user.email_verified_at,
                    conversation_count=conv_count,
                    created_at=user.created_at,
                    last_seen_at=last_seen,
                    active_sessions=sessions,
                    totp_enabled=user.totp_secret is not None,
                    oidc_mfa_verified_at=user.oidc_mfa_verified_at,
                )
            )
        return AdminUserList(items=items, total=total)

    async def register(self, user_in: UserCreate) -> User:
        """The first user to register is auto-promoted to app-admin - no separate CLI step needed.

        Gated on this deployment's sign-up policy, which is why the check sits after
        the duplicate-address one: an address that already has an account is told
        so whatever the policy says, and a closed deployment is not a way to find
        out who is registered.

        `invitation_token` is passed through and nothing here reads it: it admits an
        address the policy would otherwise refuse, and joining the organization is
        still a separate `InvitationService.accept` the client makes once it has a
        session. Registering with a token does *not* accept the invitation.
        """
        existing = await user_repo.get_by_email(self.db, user_in.email)
        if existing:
            raise AlreadyExistsError(
                message="Email already registered",
                details={"email": user_in.email},
            )

        bootstrap_candidate = not await user_repo.has_accounts(self.db)
        admission = await check_may_register(
            self.db,
            email=user_in.email,
            is_first_user=bootstrap_candidate,
            invitation_token=user_in.invitation_token,
        )
        hashed_password = await asyncio.to_thread(get_password_hash, user_in.password)
        # Hash outside the global bootstrap lock. A contender that lost while
        # hashing must satisfy the ordinary policy before it can create a row.
        is_first_user = await self._is_first_user() if bootstrap_candidate else False
        if bootstrap_candidate and not is_first_user:
            admission = await check_may_register(
                self.db,
                email=user_in.email,
                is_first_user=False,
                invitation_token=user_in.invitation_token,
            )
        pending_invite = (
            await invitation_repo.get_by_token(self.db, user_in.invitation_token)
            if user_in.invitation_token is not None
            else None
        )
        held_back = not is_first_user and await confirmation_required(self.db)
        pending_id = (
            pending_invite.id
            if held_back
            and pending_invite is not None
            and admits(pending_invite, email=user_in.email)
            else None
        )
        user = await user_repo.create(
            self.db,
            email=user_in.email,
            hashed_password=hashed_password,
            full_name=user_in.full_name,
            is_app_admin=is_first_user,
            pending_registration_invitation_id=pending_id,
        )
        waits_for_proof = await OrganizationService(self.db).settle_new_account(
            user.id,
            user_in.email,
            invitation_token=user_in.invitation_token,
            admitted_by_policy=admission == "policy",
            address_proved=not held_back,
        )
        await self._queue_welcome(user)
        if held_back:
            user.joins_default_on_confirmation = waits_for_proof
            await background_jobs.enqueue(
                self.db,
                jobs.SEND_ADDRESS_PROOF,
                jobs.AddressProof(user_id=user.id),
                dedupe_key=f"address-proof:{user.id}",
                dedupe_active=True,
            )
        return user

    async def get_or_create_oauth_account(
        self,
        *,
        provider: str,
        provider_id: str,
        email: str,
        full_name: str | None = None,
        invitation_token: str | None = None,
        admitted_by_directory: bool = False,
    ) -> OAuthAccount:
        """Email-matched existing accounts get the OAuth identity attached rather than creating a duplicate.

        `invitation_token` is the one the sign-in was started with, carried through
        the provider round trip in the session. It admits an address the policy
        would otherwise refuse and nothing else: joining the organization is still a
        separate `InvitationService.accept`. Without it an `invite_only` deployment
        refused the Google button for precisely the invitations that need a token -
        a link constraining neither an address nor a domain, which the address-based
        fallback cannot see - so one person could register with a password and not
        with the provider offered beside it.

        `admitted_by_directory` says the identity provider reported a group some
        organization has mapped, which the sign-up policy reads as an invitation.
        """
        existing = await user_repo.get_by_oauth(self.db, provider, provider_id)
        if existing:
            if existing.email_verified_at is None and existing.email.lower() == email.lower():
                await self.prove_address(
                    existing, email=existing.email, method="provider", keeps_access=False
                )
            return OAuthAccount(existing, False)

        by_email = await user_repo.get_by_email(self.db, email)
        if by_email is not None:
            if by_email.oauth_provider == provider and by_email.oauth_id not in (None, provider_id):
                # A shared address does not make another identity at this provider
                # the account's own: the link it already has stays.
                raise AuthorizationError(
                    message=(
                        "This account is linked to a different account at this provider. "
                        "Sign in with that one, or with your password."
                    )
                )
            if by_email.email_verified_at is None:
                await self.offer_address_proof(by_email)
                raise AuthorizationError(
                    message=(
                        "An account with this address exists, but the address has not been "
                        "confirmed. We sent a sign-in link to it: open it, then sign in here again."
                    ),
                    details={"reason": "address_unconfirmed"},
                )
            await user_repo.update(
                self.db,
                db_user=by_email,
                update_data={"oauth_provider": provider, "oauth_id": provider_id},
            )
            return OAuthAccount(by_email, False)

        # The second path that mints an account, and the reason the policy is not
        # simply a check inside `register`: a deployment with Google sign-in and a
        # closed sign-up form is not closed at all if this branch is ungated, and
        # nothing about the OAuth callback looks like a registration.
        is_first_user = await self._is_first_user()
        admission = await check_may_register(
            self.db,
            email=email,
            is_first_user=is_first_user,
            invitation_token=invitation_token,
            admitted_by_directory=admitted_by_directory,
        )

        user = await user_repo.create(
            self.db,
            email=email,
            hashed_password=None,
            full_name=full_name,
            oauth_provider=provider,
            oauth_id=provider_id,
            is_app_admin=is_first_user,
            email_verified_at=datetime.now(UTC),
        )
        await OrganizationService(self.db).settle_new_account(
            user.id,
            user.email,
            invitation_token=invitation_token,
            admitted_by_policy=admission == "policy",
        )
        await self._queue_welcome(user)
        return OAuthAccount(user, True)

    async def record_oidc_mfa(self, user: User) -> None:
        """Record the last successful provider MFA for the account directory."""
        await user_repo.update(
            self.db, db_user=user, update_data={"oidc_mfa_verified_at": datetime.now(UTC)}
        )

    async def record_oidc_username(self, user: User, username: str) -> None:
        """Bind the provider's `preferred_username` to this account, if nobody else had it (#3736).

        A name this account stops presenting links nobody new, and keeps the
        links it made: the homeserver kept `@name` with this person. A name a
        second account presents links nobody, and its links are undone: the
        first account to present it need not be the person the homeserver gave
        that localpart. A name that is not a Matrix localpart exactly as sent is
        recorded as no name.
        """
        keep = username if is_localpart(username) else None
        await oidc_username_repo.retire_others(self.db, user_id=user.id, keep=keep)
        if keep is None or await oidc_username_repo.claim(self.db, user_id=user.id, username=keep):
            return
        unlinked = await channel_identity_repo.unlink_vouched_by(self.db, username=keep)
        if unlinked:
            logger.warning(
                "channel_identity_vouch_revoked",
                extra={
                    "contested_by_user_id": str(user.id),
                    "identity_ids": [str(identity_id) for identity_id in unlinked],
                },
            )

    async def lock_for_sign_in(self, user_id: UUID) -> User | None:
        """Read the credential version while holding the account through session creation."""
        return await user_repo.lock_for_authentication(self.db, user_id)

    async def offer_address_proof(self, user: User) -> None:
        """Queue a sign-in link to the account's address while this request is being refused.

        In a transaction of its own, because the refusal rolls the request's back.
        Counted against the same per-address limit as the sign-in link form, and
        one queued link per account is enough.
        """
        decision = await rate_limit.consume(
            surface="auth_magic_link",
            caller=f"id:{user.email.strip().lower()}",
            limit=rate_limit.auth_limit(),
        )
        if not decision.allowed:
            return
        async with get_db_context() as db:
            await background_jobs.enqueue(
                db,
                jobs.SEND_ADDRESS_PROOF,
                jobs.AddressProof(user_id=user.id),
                dedupe_key=f"address-proof:{user.id}",
                dedupe_active=True,
            )

    async def issue_address_proof(self, user_id: UUID) -> tuple[User, str] | None:
        """A sign-in link for an account whose address is not confirmed yet, else None."""
        user = await user_repo.get_by_id(self.db, user_id)
        if user is None or user.email_verified_at is not None:
            return None
        return await self.issue_magic_link_token(user.email)

    async def prove_address(
        self,
        user: User,
        *,
        email: str,
        method: ProofMethod,
        keeps_access: bool = True,
        actor_user_id: UUID | None = None,
    ) -> bool:
        """Record that whoever holds `email` showed it, and finish what waited for that.

        Nothing happens unless `email` is still the account's address and it was
        not confirmed before. `operator` is the deployment's operator vouching
        for an account they created, and `administrator` an application
        administrator marking it confirmed (`actor_user_id`); the audit entry says
        which.

        Until this moment anybody could have registered the address and set the
        password, so unless `keeps_access` says the proof came from the person
        holding that password, the earlier password (unless just reset), sessions
        and listed acting credentials end, everything that runs on its own as the
        account is paused, and what it set up before waits for its owner's review
        (`app/services/pre_confirmation.py`). Nothing is deleted. The address is
        told.

        Returns:
            Whether what came before the proof was ended.
        """
        if not await user_repo.mark_address_proved(self.db, user_id=user.id, email=email):
            return False
        ended = not keeps_access and user.hashed_password is not None
        # Finish registration writes before revocation takes any audit-chain lock.
        await self._join_default_if_waiting(user, email)
        if ended:
            await self._end_earlier_access(
                user, clear_password=method in ("sign_in_link", "provider")
            )
        await record_audit(
            self.db,
            actor_user_id=actor_user_id or user.id,
            action="user.email_verified",
            target_type="user",
            target_id=str(user.id),
            details={"method": method, "ended_earlier_access": ended},
        )
        return ended

    async def _join_default_if_waiting(self, user: User, email: str) -> None:
        """Settle registration placement, preserving an invitation's current authority."""
        pending_id = user.pending_registration_invitation_id
        if user.joins_default_on_confirmation and await user_repo.claim_default_placement(
            self.db, user_id=user.id
        ):
            await OrganizationService(self.db).settle_proved_account(
                user.id, email, pending_invitation_id=pending_id
            )
        if pending_id is not None:
            await user_repo.update(
                self.db, db_user=user, update_data={"pending_registration_invitation_id": None}
            )

    async def _revoke_credentials(self, user: User, *, reason: RevocationReason) -> None:
        # Revoking reaches the change feed, whose socket auth imports this module.
        from app.services.credential_revocation import CredentialRevocationService

        await CredentialRevocationService(self.db).revoke_all(
            user.id, reason=reason, actor_user_id=user.id
        )

    async def _end_earlier_access(self, user: User, *, clear_password: bool) -> None:
        # Revoking reaches the change feed, whose socket auth imports this module.
        from app.services.pre_confirmation import PreConfirmationService

        update_data: dict[str, object] = {"credential_version": user.credential_version + 1}
        if clear_password:
            update_data["hashed_password"] = None
        await user_repo.update(self.db, db_user=user, update_data=update_data)
        await session_repo.deactivate_all_user_sessions(self.db, user.id)
        # Before revocation, which audits last and holds the chain lock from then on.
        await PreConfirmationService(self.db).hold(user)
        await self._revoke_credentials(user, reason="address_confirmed")
        await queue_security_notice(self.db, user_id=user.id, event="earlier_access_ended")

    async def authenticate(self, email: str, password: str) -> User:
        user = await user_repo.get_by_email(self.db, email)
        # bcrypt is ~170ms with no suspension point, so it runs in a thread rather
        # than blocking the event loop for every other request the worker holds
        # (#947). And always against a hash: an unknown address is checked against
        # `_DUMMY_HASH` rather than skipping bcrypt, so it cannot be told apart
        # from a known one by how long the refusal takes.
        stored = user.hashed_password if user and user.hashed_password else _DUMMY_HASH
        ok = await asyncio.to_thread(verify_password, password, stored)
        if not user or not user.hashed_password or not ok:
            raise AuthenticationError(
                message="Invalid email or password", details={"reason": "invalid_credentials"}
            )
        if not user.is_active:
            raise AuthenticationError(message="User account is disabled")
        if await is_held_back(self.db, user):
            await self.offer_address_proof(user)
            raise EmailConfirmationRequiredError(details={"reason": "email_unconfirmed"})
        # An account that waited for confirmation to join the default organization
        # joins on sign-in once the requirement is off.
        await self._join_default_if_waiting(user, user.email)
        return user

    async def require_confirmed_address(self, user: User) -> None:
        """Refuse an account this deployment holds back until its address is confirmed."""
        await require_confirmed_address(self.db, user)

    async def update(
        self, user_id: UUID, user_in: UserUpdate, *, current_session_id: UUID | None = None
    ) -> User:
        update_data = writable(user_in, over=User)
        if "calendar_presence" in update_data:
            # Compare under the write lock so even simultaneous saves notify once.
            user = await self.get_by_id(user_id, for_update=True)
            if update_data["calendar_presence"] == user.calendar_presence:
                del update_data["calendar_presence"]
                if not update_data:
                    return user
            elif update_data["calendar_presence"]:
                # Always let the account holder withdraw consent immediately.
                decision = await rate_limit.consume_floored(
                    surface="calendar_presence_enable",
                    caller=str(user_id),
                    limit=rate_limit.Limit(attempts=6),
                )
                if not decision.allowed:
                    raise RateLimitError(
                        details={"retry_after_seconds": decision.retry_after_seconds}
                    )
        else:
            user = await self.get_by_id(user_id)

        # `password` has no column (the row stores `hashed_password`), so writable
        # keeps an explicit null rather than dropping it. Popped unconditionally so
        # a null is a no-op, not a hash of None that reaches bcrypt as a 500 (#1497).
        new_password = update_data.pop("password", None)
        password_changed = new_password is not None
        if password_changed:
            update_data["hashed_password"] = await asyncio.to_thread(
                get_password_hash, new_password
            )
            # Bump the credential version alongside the hash, so a refresh token
            # minted before this change is refused even if it raced the session
            # revocation below and its session row survived (#1517).
            update_data["credential_version"] = user.credential_version + 1

        # A staged address change does not survive a credential or address
        # write. Both are recovery actions - the person acting on the notice
        # their old address received, or an administrator repairing the account
        # - and neither should leave an attacker's already-mailed confirmation
        # link able to move the account afterwards. The password path is also
        # covered by the token's `cv` claim; the admin address write is covered
        # only here, because it bumps no version (#1772).
        if password_changed or update_data.get("email") is not None:
            update_data["pending_email"] = None
            update_data["email_change_nonce"] = None
            update_data["magic_link_nonce"] = None
        updated = await user_repo.update(self.db, db_user=user, update_data=update_data)
        if "calendar_presence" in update_data:
            from app.services import change_feed, meeting_presence

            # The preference is global, while readings and subscribers belong
            # to each organization separately.
            for org_id in await member_repo.list_organization_ids(self.db, user_id=user_id):
                if not updated.calendar_presence:
                    spawn_after_commit(
                        self.db, meeting_presence.clear(org_id, user_id), name="clear-meeting"
                    )
                change_feed.announce_presence(self.db, organization_id=org_id, user_id=user_id)
        if password_changed:
            # A changed password revokes the account's other sessions so a stolen
            # refresh token cannot outlive it (#1439). `current_session_id` spares
            # the session that made the change; none given - an admin resetting
            # another account - revokes them all, the safe reading of a change the
            # holder did not make.
            await session_repo.deactivate_all_user_sessions(
                self.db, user_id, except_session_id=current_session_id
            )
        return updated

    async def update_current(
        self, user: User, user_in: UserUpdate, *, current_session_id: UUID | None = None
    ) -> tuple[User, str | None]:
        """A user updating their own row through `/users/me`.

        Returns the updated row and, when the patch asked for a new email
        address, the token to mail to it - the same split
        `issue_password_reset_token` draws, and for the same reason: this
        service has no mail provider and should not acquire one to write a
        column.

        `UserUpdate` carries `is_active`, and this route reaches the same column
        the admin route does - so without the same refusal an app admin could
        suspend themselves here, the exact lock-out #941 guards against one route
        over (a single-admin install then stays locked until somebody reaches a
        terminal). A non-admin deactivating their own account only affects
        themselves and an admin can restore it, so the guard is the app admin's
        alone.

        A password is refused here rather than applied: this route proves nothing
        about the current one, and honouring it would be the bypass the dedicated
        `/auth/password/change` endpoint exists to close - a stolen access token
        changing a password without the old one (#1517).
        """
        if user_in.password is not None:
            raise BadRequestError(
                message="Change your password through /auth/password/change, which proves the current one."
            )
        if user.is_app_admin and user_in.is_active is False:
            raise AuthorizationError(
                message="You cannot suspend your own account; ask another app admin to."
            )
        # The address is staged, never written here, and the rest of the patch
        # applies as it always did. `request_email_change` has the reasoning;
        # the token comes back so the route can mail it, the same split
        # `issue_password_reset_token` already draws - this service has no mail
        # provider and should not acquire one to write a column.
        email = user_in.email
        if email is None:
            return await self.update(user.id, user_in, current_session_id=current_session_id), None
        updated = await self.update(
            user.id,
            user_in.model_copy(update={"email": None}),
            current_session_id=current_session_id,
        )
        return await self.request_email_change(updated, email, session_id=current_session_id)

    async def request_email_change(
        self, user: User, new_email: str, *, session_id: UUID | None = None
    ) -> tuple[User, str | None]:
        """Stage an address change and mint the proof it waits for.

        Returns the user and the token to mail to the new address, or a `None`
        token when there is nothing to prove - the address asked for is the one
        the account already has, which clears any staging rather than raising:
        a form submitted twice is not an error a person can act on.

        Nothing is written to `users.email` here. Every mail this deployment
        sends goes to that column, so an address accepted without proof turns
        the deployment's own sender into a relay for whoever set it, and points
        this account's next password-reset link at them (#1772). The old address
        keeps receiving everything until the new one is confirmed, and is told
        that a change was asked for - which is what makes a takeover visible to
        the person losing the account.

        A **repeat of the address already staged sends nothing**, and a
        third distinct address inside the cooldown window is refused. This route
        is a console route and so unmetered, registration is open by default,
        and the address is the caller's to choose: without both, one account
        could `PATCH /users/me` in a loop and flood any inbox it names with
        verification mail sent by this deployment, at its SMTP cost and against
        its sender reputation.

        Raises:
            AlreadyExistsError: another account already holds that address. The
                check is best-effort by construction - the winner is decided by
                the unique constraint at confirmation, not here - and exists so
                the ordinary typo is refused at the moment it is made.
            RateLimitError: this account has asked for too many distinct
                addresses too quickly.
        """
        if new_email == user.email:
            return await user_repo.update(
                self.db,
                db_user=user,
                update_data={"pending_email": None, "email_change_nonce": None},
            ), None
        if new_email == user.pending_email:
            # Already staged, and the link for it is already in that inbox. A
            # form saved twice, or a profile page patched for an unrelated
            # field, is not a reason to send a second one.
            return user, None
        existing = await user_repo.get_by_email(self.db, new_email)
        if existing is not None:
            raise AlreadyExistsError(
                message="Email already registered", details={"email": new_email}
            )
        decision = await rate_limit.consume(
            surface="email_change_request",
            caller=str(user.id),
            limit=_EMAIL_CHANGE_LIMIT,
        )
        if not decision.allowed:
            raise RateLimitError(
                message="Too many email change requests. Try again shortly.",
                details={"retry_after_seconds": decision.retry_after_seconds},
            )
        nonce = secrets.token_urlsafe(16)
        updated = await user_repo.update(
            self.db,
            db_user=user,
            update_data={"pending_email": new_email, "email_change_nonce": nonce},
        )
        await record_audit(
            self.db,
            actor_user_id=user.id,
            action="user.email_change_requested",
            target_type="user",
            target_id=str(user.id),
            details={"pending_email": new_email},
        )
        return updated, create_email_change_token(
            subject=str(user.id),
            new_email=new_email,
            credential_version=user.credential_version,
            nonce=nonce,
            session_id=None if session_id is None else str(session_id),
        )

    @staticmethod
    def email_change_cancel_token(user: User) -> str | None:
        """The link the current address is sent to cancel the change staged on `user`."""
        if user.pending_email is None or user.email_change_nonce is None:
            return None
        return create_email_change_cancel_token(
            subject=str(user.id), pending_email=user.pending_email, nonce=user.email_change_nonce
        )

    async def cancel_email_change(self, token: str) -> User:
        """Drop a staged address change, from the link mailed to the current address.

        Raises:
            AuthenticationError: the link is invalid, expired, used, or for a
                staging that is no longer the one on the account.
        """
        refused = AuthenticationError(message="This link is invalid or has expired")
        payload = verify_special_token(token, expected_type="email_change_cancel")
        if payload is None:
            raise refused
        try:
            user_id = UUID(str(payload.get("sub")))
        except ValueError as exc:
            raise refused from exc
        user = await user_repo.get_by_id_for_update(self.db, user_id)
        if (
            user is None
            or user.pending_email is None
            or user.email_change_nonce is None
            or payload.get("new") != user.pending_email
            or not secrets.compare_digest(str(payload.get("n", "")), user.email_change_nonce)
        ):
            raise refused
        cancelled = user.pending_email
        updated = await user_repo.update(
            self.db, db_user=user, update_data={"pending_email": None, "email_change_nonce": None}
        )
        await record_audit(
            self.db,
            actor_user_id=None,
            action="user.email_change_cancelled",
            target_type="user",
            target_id=str(user.id),
            details={"pending_email": cancelled},
        )
        return updated

    async def confirm_email_change(self, token: str) -> tuple[User, str]:
        """Move a staged address across, once its own link comes back.

        Returns the account and the address it moved away from, which the route
        tells the change happened.

        Single-use without a second table: the move clears `pending_email`, so a
        replayed token finds nothing staged and is refused by the same branch a
        cancelled change is. The address in the token is checked against the
        staged one as well, so a token minted for one address cannot confirm a
        different one staged after it.

        A **credential change since the link was minted invalidates it**: `cv`
        rides in the token and is compared with the row's own version, so the
        password change or reset that the old address's notice tells its owner
        to make is what revokes an attacker's staged change, rather than merely
        preceding it.

        Raises:
            AuthenticationError: the link is invalid, expired, replayed, minted
                before a credential change, or for an address no longer staged.
            AlreadyExistsError: somebody else took the address in the meantime.
        """
        payload = verify_special_token(token, expected_type="email_change")
        if payload is None or "sub" not in payload or "new" not in payload or "cv" not in payload:
            raise AuthenticationError(message="This link is invalid or has expired")
        try:
            user_id = UUID(str(payload["sub"]))
        except (TypeError, ValueError) as exc:
            raise AuthenticationError(message="This link is invalid or has expired") from exc

        # Serialize confirmations without blocking a session writer's user FK.
        # Sessions are closed before the unique email write upgrades this lock.
        user = await user_repo.get_by_id_for_no_key_update(self.db, user_id)
        if user is None:
            raise AuthenticationError(message="This link is invalid or has expired")
        if user.pending_email is None or user.pending_email != payload["new"]:
            raise AuthenticationError(message="This link is invalid or has expired")
        if payload["cv"] != user.credential_version:
            raise AuthenticationError(message="This link is invalid or has expired")
        if payload.get("n") != user.email_change_nonce:
            raise AuthenticationError(message="This link is invalid or has expired")

        taken = await user_repo.get_by_email(self.db, user.pending_email)
        if taken is not None:
            raise AlreadyExistsError(
                message="Email already registered", details={"email": user.pending_email}
            )
        previous = user.email
        claimed = user.pending_email
        waited_for_proof = user.email_verified_at is None
        # Two accounts can stage the same address and confirm at the same
        # moment: each locks its own row, so neither read above sees the other,
        # and the unique index decides. Inside a savepoint, so the loser is a
        # 409 naming the address rather than an `IntegrityError` escaping as a
        # 500 - and so the outer transaction survives to report it.
        try:
            async with self.db.begin_nested():
                await session_repo.deactivate_all_user_sessions(
                    self.db, user.id, except_session_id=read_uuid_claim(payload, "sid")
                )
                updated = await user_repo.update(
                    self.db,
                    db_user=user,
                    update_data={
                        "email": claimed,
                        "pending_email": None,
                        "email_change_nonce": None,
                        "magic_link_nonce": None,
                        "email_verified_at": datetime.now(UTC),
                    },
                )
        except IntegrityError as exc:
            raise AlreadyExistsError(
                message="Email already registered", details={"email": claimed}
            ) from exc
        if waited_for_proof:
            await self._join_default_if_waiting(updated, updated.email)
        await record_audit(
            self.db,
            actor_user_id=user.id,
            action="user.email_changed",
            target_type="user",
            target_id=str(user.id),
            details={"previous_email": previous, "email": updated.email},
        )
        return updated, previous

    async def change_password(
        self,
        user: User,
        *,
        current_password: str,
        new_password: str,
    ) -> User:
        """Change a signed-in user's own password, proving they know the current one.

        The proof is what `PATCH /users/me` cannot ask for, and the reason
        self-service password change is its own endpoint rather than that route: a
        stolen access token must not be able to change a password without the old
        one (#1517). The change bumps the credential version and revokes *every*
        session - the caller's own included, because the `cv` gate would refuse a
        spared session's stale-version token at its next refresh anyway. The caller
        keeps their access through the fresh session the route opens at the new
        version, while every other device is logged out (#1439).

        Returns the updated user so the route can mint that session at the new
        `credential_version`.

        The user row is locked for the whole change, so two overlapping requests
        cannot both prove the same old hash and then have the later one overwrite
        the first, nor both read the same version and lose one of the two bumps -
        either would leave a session refreshable past a password change (#1517).

        Raises:
            AuthenticationError: the current password is wrong, or the account
                signs in through OAuth alone and has no password to change.
            NotFoundError: the account no longer exists.
        """
        locked = await user_repo.get_by_id_for_no_key_update(self.db, user.id)
        if locked is None:
            raise NotFoundError(message="User not found", details={"user_id": user.id})
        stored = locked.hashed_password
        ok = stored is not None and await asyncio.to_thread(
            verify_password, current_password, stored
        )
        if not ok:
            raise AuthenticationError(message="Current password is incorrect")
        updated = await self.update(locked.id, UserUpdate(password=new_password))
        await record_audit(
            self.db,
            actor_user_id=updated.id,
            action="user.password_changed",
            target_type="user",
            target_id=str(updated.id),
        )
        await queue_security_notice(self.db, user_id=updated.id, event="password_changed")
        return updated

    async def prove_password(self, user: User, password: str) -> None:
        """Check `user`'s own password, to confirm it is them before a sensitive action.

        Raises:
            BadRequestError: The account has no password here - it confirms by
                signing in again - or the password is wrong, named on `password`.
        """
        if not user.hashed_password:
            raise BadRequestError(
                message="This account has no password here. Sign in again to confirm it's you.",
                details={"method": "sign_in"},
            )
        if not await asyncio.to_thread(verify_password, password, user.hashed_password):
            raise refused_field("password", "That password is not right")

    async def update_avatar(self, user_id: UUID, file_data: bytes, content_type: str) -> User:
        ALLOWED_AVATAR_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
        if content_type not in ALLOWED_AVATAR_TYPES:
            raise ValueError("Only JPEG, PNG, WebP, and GIF images are allowed")
        if len(file_data) > 2 * 1024 * 1024:
            raise ValueError("Avatar image too large. Maximum 2MB.")

        storage = get_file_storage()

        user = await self.get_by_id(user_id)
        if user.avatar_url:
            with contextlib.suppress(Exception):
                await storage.delete(user.avatar_url)

        # Stored under a suffix from the validated type, not the caller's
        # filename: the served type is guessed from the name on disk, so a valid
        # image uploaded as `avatar` or `avatar.txt` would otherwise be
        # unrenderable (#702).
        storage_path = await storage.save(
            f"avatars/{user_id}", avatar_filename(content_type), file_data
        )
        return await user_repo.update(
            self.db, db_user=user, update_data={"avatar_url": storage_path}
        )

    async def delete(self, user_id: UUID) -> User:
        """Remove the account, what is about the person, and nothing the team owns.

        Three steps, in this order and for reasons each has its own comment:
        lock, hand on what the organization owns, and only then delete. The
        purge between the second and the third is what no cascade reaches -
        agent notes keyed by a string, platform identities the key merely
        unlinks, and workspaces owned by a string reference (#1421). Inside the
        same transaction, so a deletion that fails afterwards takes it with it.

        The one thing that cannot be inside it is the files: the bytes under
        `MEDIA_DIR` are unlinked after the commit, because an unlink a rollback
        undoes leaves a restored row pointing at nothing.

        Raises:
            NotFoundError: No such user.
            BadRequestError: The user is the sole owner of a shared organization,
                or its ownership changed while the deletion was being prepared.
            ConcurrentChangeError: A knowledge collection created during the
                deletion is being worked on by something else, or the account's
                rows stayed busy through every attempt to lock them. Nothing
                was deleted; the caller retries.
        """
        return await self._delete_locked(await self._lock_account(user_id))

    async def delete_own(
        self, user_id: UUID, *, verify_sign_in: Callable[[], Awaitable[None]]
    ) -> None:
        """Erase a regular account after its own session confirms the request."""
        locked = await self._lock_account(user_id)
        # Authentication loaded the user before the row was locked. A concurrent
        # promotion has to be read from the locked row before allowing deletion.
        await self.db.refresh(locked.user, attribute_names=["is_app_admin"])
        if locked.user.is_app_admin:
            raise AuthorizationError(
                message="An app administrator must ask another app administrator to delete their account."
            )
        # Step-up also locks the user's row. Do it after deletion has acquired
        # the account and organization locks in its established order.
        await verify_sign_in()
        await self._delete_locked(locked)

    async def _delete_locked(self, locked: _LockedAccount) -> User:
        """`delete`, once `_lock_account` holds what the deletion locks."""
        user = locked.user
        user_id = user.id
        await self._release_owned_rows(user_id, locked_heirs=locked.heirs)
        # Read before the row goes. `chat_files` cascades from `users`, so the
        # rows naming each upload disappear with the account and the bytes stay
        # on disk - an erasure that leaves the person's documents where they
        # were has not erased them, and nothing left can find them afterwards
        # (#1421).
        attachments = await personal_data_repo.attachment_paths_of(self.db, user_id)
        # And what their agents generated in those conversations (#2310): the
        # cascade would leave those rows with no conversation and the bytes
        # readable by the organization. After `_release_owned_rows`, so a project
        # chat the person started - kept for the team - keeps its media too.
        await conversation_repo.invalidate_author_checkpoints(self.db, user_id=user_id)
        await GeneratedMediaService(self.db).forget_user(user_id)
        await PersonalDataService(self.db).purge(user_id)
        # Memberships go by cascade, which `end_membership` never sees, so a room
        # the person owned is handed on or archived here instead (#3902).
        await RoomService(self.db).leave_everywhere(user_id)
        from app.services.subscription_accounts import queue_wipe_person

        await queue_wipe_person(self.db, user_id)
        await user_repo.delete(self.db, user_id)
        if attachments:
            # After the commit, for the reason #1293 gives: an unlink undone by
            # a rollback leaves a restored row pointing at a file that is gone.
            spawn_after_commit(
                self.db,
                delete_files_best_effort(attachments),
                name="delete-account-attachments",
            )
        return user

    async def _lock_user_rows(
        self, user_id: UUID, *, app_admins: bool, nowait: bool
    ) -> _LockedAccount:
        """Lock this user's row and every heir's, in ascending id order (#1134).

        With `app_admins`, the deployment's app-admin set first, in its own id
        order (#1208) - the rows `admin_delete` decides the last-admin rule on.
        `FOR NO KEY UPDATE`, which serialises two deletions and a demotion as
        `FOR UPDATE` did, but not against the `FOR KEY SHARE` every write
        referencing an administrator takes: with `nowait` those would refuse a
        deletion unrelated to them.
        With `nowait`, a row another transaction holds raises (SQLSTATE `55P03`)
        instead of waiting: see `_lock_account`.

        The self lock serves #1115: held before the reconcile's reads, it makes a
        private secret or personal org inserted concurrently (both take FOR KEY
        SHARE on this row) wait, so the reconcile sees every child there is - a
        fresh read under READ COMMITTED - rather than 500ing on a CHECK/RESTRICT
        blocker that landed between the reconcile and the DELETE.

        The peer owners are locked here too, and in a stable order with self, because
        `reassign_creator` hands a solely-created shared org to an heir and so
        takes FOR KEY SHARE on the heir's user row through the FK. Two users who
        co-own each other's shared orgs self-deleting at once would each hold a
        lock on their own row and then wait for the other's - a cycle Postgres
        breaks by aborting one with a 40P01 500. Taking every user-row lock in
        ascending id order makes both requests queue on the lower id first, so
        the cycle cannot form (#1134). The same locks serialize concurrent
        deletion of the last two owners even when neither created the organization.

        Self is FOR UPDATE (for #1115); the heirs are FOR NO KEY UPDATE, one step
        weaker. It still conflicts with the other self-delete's FOR UPDATE, so the
        ordering holds, but it does *not* conflict with the FOR KEY SHARE an
        unrelated foreign-key write takes on an heir - a channel identity relinked
        to them, say - which FOR UPDATE would have, turning that write into a fresh
        cross-table deadlock this fix must not introduce.

        Returns:
            The locked user, and the heir ids locked with them. The second is
            what `_release_owned_rows` checks its own authoritative read against:
            memberships are not locked here, so an ownership change landing
            between the two reads could name an heir this never locked, and
            `reassign_creator` would then take that user's FK lock outside the
            ordered sequence - the cycle again, by another door (#1268).

        Raises:
            NotFoundError: No such user.
        """
        administrators: list[UUID] = []
        if app_admins:
            administrators = await user_repo.app_admin_ids_for_no_key_update(self.db, nowait=nowait)
        shared_org_ids = {
            org.id
            for org in await organization_repo.list_created_by(self.db, user_id)
            if not org.is_personal
        }
        shared_org_ids.update(
            org.id for org in await organization_repo.list_owned_by(self.db, user_id)
        )
        heir_ids: set[UUID] = set()
        for org_id in shared_org_ids:
            heir = await member_repo.other_owner_id(
                self.db, organization_id=org_id, exclude_user_id=user_id
            )
            if heir is not None:
                heir_ids.add(heir)

        user: User | None = None
        for uid in sorted({user_id, *heir_ids}):
            if uid == user_id:
                user = await user_repo.get_by_id_for_update(self.db, uid, nowait=nowait)
            else:
                await user_repo.get_by_id_for_no_key_update(self.db, uid, nowait=nowait)
        if user is None:
            raise NotFoundError(message="User not found", details={"user_id": user_id})
        return _LockedAccount(
            user=user, heirs=frozenset(heir_ids), app_admins=tuple(administrators)
        )

    async def _release_owned_rows(self, user_id: UUID, *, locked_heirs: frozenset[UUID]) -> None:
        """Hand on or remove what would otherwise block the user's deletion (#9).

        Three FK/CHECK pairs make a bare `DELETE users` 500: a private secret's
        owner is `SET NULL` under a check that forbids an ownerless private
        secret; every signup creates a personal org, and `created_by_user_id` is
        `RESTRICT`. Each is resolved here in the request's own transaction, before
        the row goes.

        A fourth case is not a 500 but a silent orphan: a user who is the sole
        Owner of an org they did *not* create takes its last owner membership with
        them (`ON DELETE CASCADE`), leaving nobody who can manage it. That is
        refused here too (#1117).

        A fifth is another silent orphan: the user's personal-scoped knowledge
        bases. `owner_user_id` and `organization_id` are both `SET NULL`, so the
        org purge below (which handles only org-scoped collections) never reaches
        them, and their documents, files and vector table would be retained and
        unreachable while the collection name kept blocking reuse. They are torn
        down explicitly, with the same store the org purge needs (#1131).

        A sixth is a loss rather than an orphan: a project's chat the user
        started, which the `users` cascade would delete for every teammate who
        reads and continues it. It is kept, with no starter.
        """
        from app.services.rag.embeddings import EmbeddingService
        from app.services.rag.vectorstore import process_vector_store

        # Every refusal is decided first, before any irreversible cleanup. The
        # personal-KB and personal-org teardown below drop vector tables and
        # unlink files through sessions of their own, and a BadRequestError raised
        # afterwards cannot undo them: the request session rolls the relational
        # deletes back, and the restored rows then point at data already gone
        # (#1131). So the sole-owner checks run in a side-effect-free pass, and
        # the heir each shared org is handed to is captured here and reused below
        # rather than re-read after the cleanup.
        created = await organization_repo.list_created_by(self.db, user_id)
        # Ownership can move without the creator FK. The same guard protects
        # each shared organization the user owns or created.
        shared_org_ids = {org.id for org in created if not org.is_personal}
        shared_org_ids.update(
            org.id for org in await organization_repo.list_owned_by(self.db, user_id)
        )
        heirs: dict[UUID, UUID] = {}
        for org_id in shared_org_ids:
            heir = await member_repo.other_owner_id(
                self.db, organization_id=org_id, exclude_user_id=user_id
            )
            if heir is None:
                raise BadRequestError(
                    message="Cannot delete the sole owner of a shared organization; "
                    "transfer ownership or delete the organization first",
                    details={"user_id": user_id, "organization_id": org_id},
                )
            if heir not in locked_heirs:
                # The replacement owner's own deletion could already be in
                # progress. Taking their lock here would break the row order
                # above, including the creator handoff protected by #1268.
                raise BadRequestError(
                    message="Ownership of one of this account's organizations changed while "
                    "the deletion was being prepared; try again",
                    details={"user_id": user_id, "organization_id": org_id},
                )
            heirs[org_id] = heir

        await organization_secret_repo.promote_owned_private_to_org(self.db, owner_user_id=user_id)
        # A project's chat is the team's, not its starter's: teammates read and
        # continue it, and the cascade from `users` would take it - transcript and
        # all - with the account. Unowned, it stays with the project; the
        # person's own chats outside any project still go.
        await conversation_repo.release_project_chats(self.db, user_id=user_id)

        await self._purge_personal_collections(user_id)

        vector_store = self._vector_store or process_vector_store(
            settings.rag, EmbeddingService(settings=settings.rag)
        )
        org_service = OrganizationService(self.db, vector_store=vector_store)
        for org in created:
            if org.is_personal:
                await org_service.purge(org)
            else:
                await organization_repo.reassign_creator(
                    self.db, org=org, new_creator_id=heirs[org.id]
                )

    async def _lock_account(self, user_id: UUID, *, app_admins: bool = False) -> _LockedAccount:
        """Take every lock the deletion needs before it changes anything (#2638, #2682).

        In this order, inside a savepoint:

        1. the `COLLECTION_TEARDOWN` names of the personal bases and of the
           personal organizations' own bases, sorted - before the organization,
           because a claim takes the name and then the organization's foreign
           key (#1387);
        2. the personal organizations' service connections and every connection
           the person created, in any organization, sorted together and
           `FOR NO KEY UPDATE` (`service_connection_repo.hold_owned_or_created`)
           - before the organizations, because a settings PATCH naming a speech
           server locks the connection and then the organization, as
           `OrganizationService.purge` takes them, and no stronger, because a
           PATCH that already wrote the organization's row may still reference one
           of them. The `DELETE` of the user row nulls `created_by_user_id` on
           each connection the person created; left to it, that waited for a
           shared organization's deletion holding the connection, while holding
           the person's memberships, which that deletion's cascade then waited
           for;
        3. the personal organizations `FOR UPDATE`, before anything under them is
           deleted: an ingest's spend takes the organization and then one of its
           documents, the order `OrganizationService.purge` locks them in, and
           deleting the documents first inverted it (#2638);
        4. the user rows (`_lock_user_rows`), `NOWAIT`;
        5. a connection the person created since step 2, `NOWAIT`
           (`service_connection_repo.lock_created_nowait`): it cannot appear once
           the user row is held, but one that did before may be held by something
           this phase never ordered itself against. Busy, it starts the phase over as a busy
           user row does, and step 2 then waits for it;
        6. conversations the person owns or authored, `NOWAIT`, before their checkpoints
           are invalidated and their author references disappear;
        7. the names of bases created while this waited (`_hold_late_names`).

        The user rows are never waited for while the organization is held, nor
        the organization while a user row is. A write for this person takes both
        `FOR KEY SHARE` through its foreign keys, in the order its table's
        constraints fire, and that order differs between tables: a knowledge base
        or a notification takes the organization first, an agent or a vault secret
        the user first. Holding either while waiting for the other deadlocks with
        one of the two kinds, so when a user row is busy the savepoint is rolled
        back - which releases the names, the organization and any user row it
        took - the user rows are waited for in a savepoint of their own, released
        again, and the phase starts over. That wait takes the rows one after
        another, so it can still deadlock with a writer taking two of them the
        other way round; Postgres then aborts the wait, which is one more round,
        not a failure. Whatever the transaction held before this call it keeps
        throughout - nothing for a request, the earlier accounts for
        `delete_non_admins`.

        Raises:
            NotFoundError: No such user.
            ConcurrentChangeError: A base created during the deletion has a name
                something else is working on right now, or the user rows or a
                connection the person created were still being taken by other
                writers after `_ACCOUNT_LOCK_SECONDS`. Nothing was deleted.
        """
        from app.repositories import telephony as phone_repo

        # Phone admission takes this before creating its intent. Never wait while
        # a bulk deletion may already hold another account's rows or audit lock.
        if not await try_hold_subject(self.db, LockScope.PERSONAL_DATA_PER_USER, user_id):
            raise ConcurrentChangeError(
                message="This account is busy; nothing was deleted. Try again."
            )
        if await phone_repo.user_has_unfinished_calls(self.db, user_id):
            raise ConflictError(message="End all telephone calls before deleting this account")
        # Created with the account (`create_personal_org`) and never afterwards,
        # so a read before the locks is the set the locks need.
        personal_orgs = [
            org
            for org in await organization_repo.list_created_by(self.db, user_id)
            if org.is_personal
        ]
        deadline = time.monotonic() + _ACCOUNT_LOCK_SECONDS
        while True:
            try:
                async with self.db.begin_nested():
                    names = await self._teardown_names(user_id, personal_orgs)
                    for collection in sorted(names):
                        await hold_name(self.db, LockScope.COLLECTION_TEARDOWN, collection)
                    await service_connection_repo.hold_owned_or_created(
                        self.db, [org.id for org in personal_orgs], user_id=user_id
                    )
                    for org in sorted(personal_orgs, key=lambda org: org.id):
                        await organization_repo.get_by_id_for_update(self.db, org.id)
                    locked = await self._lock_user_rows(user_id, app_admins=app_admins, nowait=True)
                    await service_connection_repo.lock_created_nowait(self.db, user_id=user_id)
                    # A message insert locks its conversation before its author FK.
                    # Never wait for that history while holding the user row.
                    await conversation_repo.lock_authored_histories(self.db, user_id=user_id)
                    await self._hold_late_names(user_id, personal_orgs, names)
            except DBAPIError as failed:
                if getattr(failed.orig, "sqlstate", None) != LOCK_NOT_AVAILABLE:
                    raise
            else:
                return locked
            if time.monotonic() >= deadline:
                raise ConcurrentChangeError(
                    message=(
                        "This account is being changed by something else right now. "
                        "Nothing was deleted; try again."
                    ),
                    details={"user_id": user_id},
                )
            # Whoever holds a user row may be waiting for the organization just
            # let go of; it finishes, and only then does this try again.
            try:
                async with self.db.begin_nested() as waiting:
                    await self._lock_user_rows(user_id, app_admins=app_admins, nowait=False)
                    await waiting.rollback()
            except DBAPIError as failed:
                if getattr(failed.orig, "sqlstate", None) != _DEADLOCK_DETECTED:
                    raise

    async def _hold_late_names(
        self, user_id: UUID, personal_orgs: list[Organization], names: set[str]
    ) -> None:
        """Take the names of bases the first read of `names` missed, without waiting.

        That read has no row lock, so a base committed while the organization
        lock waited - a claim that lock waited for - is found only by this second
        read under it. Its name is taken without waiting, as the purge does
        (#1389): a claim holding that name may be waiting for the organization
        this holds. No base can appear after this read, because a new base
        references the locked organization or, for a personal base, the locked
        user.

        Raises:
            ConcurrentChangeError: Such a name is held by something else.
        """
        late = await self._teardown_names(user_id, personal_orgs) - names
        for collection in sorted(late):
            if not await try_hold_name(self.db, LockScope.COLLECTION_TEARDOWN, collection):
                raise ConcurrentChangeError(
                    message=(
                        "A knowledge collection was created while this account was being "
                        "deleted, and something else is working on it right now. Nothing "
                        "was deleted; try again."
                    ),
                    details={"collection_name": collection},
                )

    async def _teardown_names(self, user_id: UUID, personal_orgs: list[Organization]) -> set[str]:
        """The collection names the account's deletion tears down."""
        names = {
            kb.collection_name
            for kb in await knowledge_base_repo.list_personal_by_owner(self.db, user_id)
        }
        for org in personal_orgs:
            names.update(
                kb.collection_name
                for kb in await knowledge_base_repo.list_org_scoped(self.db, org.id)
            )
        return names

    async def _purge_personal_collections(self, user_id: UUID) -> None:
        """Remove the user's personal-scoped knowledge bases whole (#1131).

        Mirrors `OrganizationService.purge`'s collection teardown for the rows the
        org purge cannot see. Each base's document rows and the base row go in the
        request's transaction; the stored files and the physical `rag_<collection>`
        tables are a cleanup job queued in this transaction
        (`queue_external_state_cleanup`), so a rollback keeps them, a worker
        restart mid-cleanup does not orphan them (#1349), and
        the drop takes the `COLLECTION_TEARDOWN` lock and goes ahead only while the
        name is reserved, so a name a second base still holds - or is mid-claim
        on - keeps its table (#913, #1355). A table is queued for drop
        only when no other base claims the name; it is not tenant-unique, so two
        bases can share one.
        """
        from app.services.knowledge_base import KnowledgeBaseService

        personal = await knowledge_base_repo.list_personal_by_owner(self.db, user_id)
        ordered = sorted(personal, key=lambda kb: kb.collection_name)
        for collection in dict.fromkeys(kb.collection_name for kb in ordered):
            await hold_name(self.db, LockScope.COLLECTION_TEARDOWN, collection)
        for kb in ordered:
            await KnowledgeBaseService(self.db).purge(kb)

    async def set_deployment_admin(
        self,
        user_id: UUID,
        change: DeploymentAdminChange,
        *,
        admin: User,
        session_id: UUID | None,
        mfa: MfaService,
    ) -> None:
        """Serialize with other revocations and account deletion before rechecking the actor."""
        if user_id == admin.id:
            raise AuthorizationError(message="You cannot change your own deployment admin access.")
        if admin.id not in await user_repo.app_admin_ids_for_no_key_update(self.db):
            raise AuthorizationError(message="App admin privileges required")
        await DeploymentSettingsService(self.db).require_password_sign_in()
        await mfa.confirm_admin_change(
            admin,
            session_id,
            change.password.get_secret_value(),
            change.code.get_secret_value() if change.code else None,
        )
        target = await self.get_by_id(user_id, for_update=True)
        if change.enabled and not target.is_active:
            raise BadRequestError(message="Reactivate the account before granting admin access.")
        if target.is_app_admin == change.enabled:
            raise ConflictError(message="Admin access already changed. Refresh the user list.")
        await user_repo.update(
            self.db, db_user=target, update_data={"is_app_admin": change.enabled}
        )
        await session_repo.deactivate_all_user_sessions(self.db, user_id)

    async def admin_update(
        self, user_id: UUID, user_in: UserUpdate, *, acting_admin_id: UUID
    ) -> User:
        """An app admin updating another user's row, refusing self-suspension.

        `is_active` is enforced on the very next request, so an admin flipping
        their own to false is signed out of a deployment they administer - and on
        a single-admin install that ends administration until somebody reaches a
        terminal (#941). An admin genuinely leaving does it through another admin,
        which is also what keeps the audit trail readable.

        Only `is_active` is guarded because it is the only privilege this schema
        carries. Deployment access has its own confirmation endpoint.
        """
        if user_id == acting_admin_id and user_in.is_active is False:
            raise AuthorizationError(
                message="You cannot suspend your own account; ask another app admin to."
            )
        # The same set `admin_delete` locks, and first among the user rows for the
        # same reason. This route updates a `users` row and then audits; a
        # concurrent delete locks the app-admin set and its target and then
        # audits. Without a shared first lock the two take the target row and the
        # admin set in opposite orders, and the deadlock aborts a whole PATCH
        # rather than one notification (#1763).
        #
        # `FOR UPDATE` rather than the key-share the notification audience
        # takes: this transaction goes on to *write* the target row, and taking
        # a weaker lock on a set it then upgrades inside is its own ABBA - two
        # PATCHes of different admins would each hold the other's key share.
        await user_repo.app_admin_ids_for_update(self.db)
        return await self.update(user_id, user_in)

    async def admin_set_address_confirmed(
        self, user_id: UUID, *, confirmed: bool, acting_admin_id: UUID
    ) -> User:
        """An app admin marking a person's address confirmed, or not.

        Confirming is the administrator vouching for the address: nothing the
        account had before ends, and what waited for the confirmation - the
        default organization - follows. Unconfirming makes the next sign-in link
        the address's first proof again, with everything a first proof does.

        Locks the app-admin set first, as `admin_update` does, because the route
        notifies administrators after it audits.
        """
        await user_repo.app_admin_ids_for_update(self.db)
        user = await self.get_by_id(user_id)
        if confirmed:
            await self.prove_address(
                user, email=user.email, method="administrator", actor_user_id=acting_admin_id
            )
        else:
            await user_repo.clear_address_proof(self.db, user_id=user.id)
        await self.db.refresh(user)
        return user

    async def admin_delete(self, user_id: UUID, *, acting_admin_id: UUID) -> User:
        """An app admin deleting a user, refusing self-deletion.

        Deleting your own row takes the account and its conversations with it, and
        on a single-admin install leaves the deployment with no administrator (#941).
        Revocation and deletion both lock the administrator set before changing it.

        **That held for one request at a time and not for two.** A and B deleting
        each other both passed the not-self check, locked different target rows,
        never contended, and both committed - nobody left who could sign in to
        administer the deployment (#1208). So the second check is on the app-admin
        *set*, taken under a lock in a fixed order: the later request waits, re-reads
        after the first commits, and is refused because it would empty the set. The
        set is locked on every admin deletion, target in it or not: taking it
        first among the user rows and always is what makes the order total, and
        deleting a user is an administrator's action rather than a hot path. It is
        taken inside the deletion's lock phase (`_lock_account`), so that, deleting
        an app admin, the target's row is never held while the phase waits for
        their personal organization (#2682).
        """
        if user_id == acting_admin_id:
            raise AuthorizationError(
                message="You cannot delete your own account; ask another app admin to."
            )
        locked = await self._lock_account(user_id, app_admins=True)
        if user_id in locked.app_admins and len(locked.app_admins) < 2:
            raise AuthorizationError(
                message="This is the deployment's last app admin; promote another one first.",
                details={"app_admins": len(locked.app_admins)},
            )
        return await self._delete_locked(locked)

    async def issue_password_reset_token(self, email: str) -> tuple[User, str] | None:
        """Returns None (not raises) to avoid leaking whether the email is registered."""
        user = await user_repo.get_by_email(self.db, email)
        if user is None or not user.is_active:
            return None
        token = create_password_reset_token(
            subject=str(user.id), credential_version=user.credential_version
        )
        return user, token

    @staticmethod
    def password_reset_url(token: str, *, return_to: str | None = None) -> str:
        """The reset page for `token`, carrying on where the visitor was headed, if anywhere."""
        query = {"token": token} | ({"returnTo": return_to} if return_to else {})
        return f"{settings.FRONTEND_URL.rstrip('/')}/reset-password?{urlencode(query)}"

    async def admin_password_reset(
        self,
        user_id: UUID,
        *,
        actor_id: UUID,
        delivery: Literal["email", "link"],
        ip_address: str | None,
    ) -> str | None:
        """Issue recovery for an active account and record the administrator's action."""
        user = await self.get_by_id(user_id)
        if not user.is_active:
            raise ConflictError(message="Reactivate this account before issuing a reset link.")
        url = self.password_reset_url(
            create_password_reset_token(
                subject=str(user.id), credential_version=user.credential_version
            )
        )
        if delivery == "email":
            mail = get_email_service()
            if not mail.delivers:
                raise ConfigurationError(message="Email delivery is unavailable. Use a reset link.")
            app_name = await DeploymentSettingsService(self.db).effective_app_name()
            result = await mail.send_password_reset(
                to=user.email, name=user.full_name or user.email, reset_url=url, app_name=app_name
            )
            if not result.accepted:
                raise ExternalServiceError(
                    message="Reset email was not accepted. Use a reset link."
                )
        await record_audit(
            self.db,
            actor_user_id=actor_id,
            action="admin.user.password_reset",
            target_type="user",
            target_id=str(user.id),
            details={"delivery": delivery},
            ip_address=ip_address,
        )
        return url if delivery == "link" else None

    async def confirm_password_reset(self, token: str, new_password: str) -> User:
        """Set a new password from a reset link, ending every session.

        What acts as the person without a session stays, unless the reset is the
        first confirmation of the address (:meth:`prove_address`).
        """
        payload = verify_special_token(token, expected_type="password_reset")
        if payload is None or "sub" not in payload:
            raise AuthenticationError(message="Reset link is invalid or has expired")
        try:
            user_id = UUID(str(payload["sub"]))
        except (TypeError, ValueError) as exc:
            raise AuthenticationError(message="Reset link is invalid or has expired") from exc

        user = await user_repo.get_by_id_for_no_key_update(self.db, user_id)
        if user is None or payload.get("cv") != user.credential_version:
            raise AuthenticationError(message="Reset link is invalid or has expired")
        if not user.is_active:
            raise AuthenticationError(message="Account is disabled")

        await user_repo.update(
            self.db,
            db_user=user,
            update_data={
                "hashed_password": await asyncio.to_thread(get_password_hash, new_password),
                # Bumped for the same reason the self-service change bumps it: a
                # refresh racing the revocation below must not rotate a token
                # minted before the reset (#1517). It is also what revokes an
                # outstanding email-change link, which carries the version it
                # was minted at (#1772).
                "credential_version": user.credential_version + 1,
                # And the staging itself goes, so the console stops showing an
                # address the recovered account is no longer moving to.
                "pending_email": None,
                "email_change_nonce": None,
            },
        )
        # Revoke any active sessions so a previously-issued refresh token cannot
        # outlive a password reset. The current request returns no tokens - the
        # user must log in again.
        await session_repo.deactivate_all_user_sessions(self.db, user.id)
        await self.prove_address(
            user, email=user.email, method="password_reset", keeps_access=False
        )
        await record_audit(
            self.db,
            actor_user_id=user.id,
            action="user.password_reset",
            target_type="user",
            target_id=str(user.id),
        )
        await queue_security_notice(self.db, user_id=user.id, event="password_reset")
        return user

    async def issue_magic_link_token(
        self, email: str, *, return_to: str | None = None
    ) -> tuple[User, str] | None:
        user = await user_repo.get_by_email(self.db, email)
        if user is None or not user.is_active:
            return None
        nonce = secrets.token_urlsafe(16)
        user = await user_repo.update(
            self.db, db_user=user, update_data={"magic_link_nonce": nonce}
        )
        token = create_magic_link_token(
            subject=str(user.id),
            return_to=return_to,
            email=user.email,
            nonce=nonce,
            credential_version=user.credential_version,
        )
        return user, token

    async def mail_magic_link(self, email: str, *, return_to: str | None, app_name: str) -> None:
        """Mail a sign-in link to an active account at `email`, once its nonce has committed.

        Sent after the commit, so a link never reaches an inbox before the nonce
        that makes it valid is stored. Says nothing either way about the address.
        """
        issued = await self.issue_magic_link_token(email, return_to=return_to)
        if issued is None:
            return
        user, token = issued
        spawn_after_commit(
            self.db,
            _sign_in_link_email(
                user.id,
                user.email,
                user.full_name or user.email,
                f"{settings.FRONTEND_URL.rstrip('/')}/auth/magic-link?token={token}",
                app_name,
            ),
            name="sign-in-link-email",
        )

    async def consume_magic_link_token(
        self, token: str, *, current_refresh_token: str | None = None
    ) -> SignInLinkUse:
        """The account the link is for, and where it was headed.

        Caller is responsible for minting access/refresh tokens for the returned
        user. The return path comes back rather than being applied here: it is
        the client that navigates, and `postSignInDestination` on that side is
        the one place deciding whether a path is safe to honour - the same
        judgement for a password login, an OAuth callback and this (#1214).

        The link signs in once: it is spent here, and refused if a newer link was
        sent since, or the password changed since it was. A link that confirms the
        address keeps the password only when `current_refresh_token` names a live
        session of this account signed in with it (:meth:`prove_address`).
        """
        payload = verify_special_token(token, expected_type="magic_link")
        if payload is None or "sub" not in payload:
            raise AuthenticationError(message="Magic link is invalid or has expired")
        try:
            user_id = UUID(str(payload["sub"]))
        except (TypeError, ValueError) as exc:
            raise AuthenticationError(message="Magic link is invalid or has expired") from exc

        user = await self.get_by_id(user_id)
        if not user.is_active:
            raise AuthenticationError(message="Account is disabled")
        nonce = payload.get("n")
        if (
            not isinstance(nonce, str)
            or payload.get("cv") != user.credential_version
            or not await user_repo.claim_magic_link(
                self.db,
                user_id=user.id,
                nonce=nonce,
                credential_version=user.credential_version,
            )
        ):
            raise AuthenticationError(message="Magic link is invalid or has expired")
        cleared = False
        sent_to = payload.get("email")
        if isinstance(sent_to, str):
            cleared = await self.prove_address(
                user,
                email=sent_to,
                method="sign_in_link",
                keeps_access=await SessionService(self.db).opened_with_password(
                    user.id, current_refresh_token
                ),
            )
        claimed = payload.get("rt")
        return SignInLinkUse(user, claimed if isinstance(claimed, str) else None, cleared)
