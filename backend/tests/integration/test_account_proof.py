"""Whether an account's address was shown to be its own, and what waits for that.

A password account's address is only typed. Until whoever holds it shows it, a
provider or the directory signing in with the same address does not reach the
account and an invitation link limited to its domain does not admit it; where
the deployment requires confirmed addresses, it joins no default organization
either. A sign-in link, a completed reset, a
completed address change or the deployment's operator confirm it. Against a
real database.
"""

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.exceptions import AuthenticationError, AuthorizationError
from app.core.permissions import Perm
from app.core.security import create_password_reset_token, get_password_hash
from app.db.models.api_key import ApiKey
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.background_job import BackgroundJob
from app.db.models.organization import Invitation, Organization
from app.db.models.user import User
from app.repositories import (
    deployment_settings_repo,
    invitation_repo,
    member_repo,
    organization_repo,
    user_repo,
)
from app.schemas.api_key import ApiKeyCreate
from app.schemas.credential_revocation import RevocationReason
from app.schemas.user import UserCreate
from app.services import rate_limit
from app.services import user as user_module
from app.services.api_key import ApiKeyService
from app.services.directory.sign_in import DIRECTORY_PROVIDER
from app.services.invitation import InvitationService
from app.services.session import SessionService
from app.services.user import UserService
from app.worker import jobs
from app.worker.tasks import account_mail_tasks
from tests.integration.test_workflow_exposures import _ctx, _org

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_PASSWORD = "the-right-password"


@pytest.fixture
def one_transaction(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """Work that opens a session of its own uses the test's, so it is seen and rolled back."""

    @asynccontextmanager
    async def same_session() -> AsyncIterator[AsyncSession]:
        yield db

    monkeypatch.setattr(user_module, "get_db_context", same_session)
    monkeypatch.setattr(account_mail_tasks, "get_db_context", same_session)


async def _person(db: AsyncSession, *, email_verified_at: datetime | None = None) -> User:
    return await user_repo.create(
        db,
        email=f"{uuid.uuid4().hex}@acme.com",
        hashed_password=get_password_hash(_PASSWORD),
        email_verified_at=email_verified_at,
    )


async def _proof_links(db: AsyncSession, user: User) -> int:
    rows = await db.execute(
        select(BackgroundJob).where(BackgroundJob.kind == jobs.SEND_ADDRESS_PROOF.kind)
    )
    return sum(1 for job in rows.scalars() if job.payload.get("user_id") == str(user.id))


async def _company(db: AsyncSession) -> Organization:
    founder = await _person(db, email_verified_at=datetime.now(UTC))
    company = await organization_repo.create(
        db, name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=founder.id
    )
    await deployment_settings_repo.upsert(
        db,
        update_data={
            "personal_organizations": False,
            "default_organization_id": company.id,
            "default_organization_role": "member",
        },
    )
    return company


async def _mailed_link(db: AsyncSession, user: User) -> str:
    """Run the queued job and return the link it mailed."""
    mail = AsyncMock()
    with patch.object(account_mail_tasks, "get_email_service") as service:
        service.return_value.send_email_verification = mail
        await account_mail_tasks.send_address_proof(jobs.AddressProof(user_id=user.id))
    mail.assert_awaited_once()
    return mail.await_args.kwargs["verify_url"].rpartition("token=")[2]


@pytest.mark.usefixtures("one_transaction")
class TestAProviderReachingAnAddressNobodyConfirmed:
    @pytest.mark.parametrize("provider", ["google", "oidc", DIRECTORY_PROVIDER])
    async def test_is_refused_and_the_account_keeps_no_identity_of_it(
        self, db: AsyncSession, provider: str
    ):
        squatted = await _person(db)

        with pytest.raises(AuthorizationError) as refused:
            await UserService(db).get_or_create_oauth_account(
                provider=provider, provider_id="the-mailbox-owner", email=squatted.email
            )

        assert refused.value.details == {"reason": "address_unconfirmed"}
        await db.refresh(squatted)
        assert squatted.oauth_provider is None and squatted.oauth_id is None

    async def test_the_refusal_mails_the_address_one_sign_in_link(self, db: AsyncSession):
        squatted = await _person(db)
        service = UserService(db)

        for _ in range(2):
            with pytest.raises(AuthorizationError):
                await service.get_or_create_oauth_account(
                    provider="google", provider_id="the-mailbox-owner", email=squatted.email
                )

        assert await _proof_links(db, squatted) == 1

    async def test_no_link_is_queued_past_the_sign_in_link_limit(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ):
        squatted = await _person(db)
        monkeypatch.setattr(
            rate_limit,
            "consume",
            AsyncMock(return_value=rate_limit.Decision(allowed=False, retry_after_seconds=60)),
        )

        with pytest.raises(AuthorizationError):
            await UserService(db).get_or_create_oauth_account(
                provider="google", provider_id="the-mailbox-owner", email=squatted.email
            )

        assert await _proof_links(db, squatted) == 0

    async def test_opening_the_link_confirms_it_and_the_provider_then_links(self, db: AsyncSession):
        person = await _person(db)
        service = UserService(db)
        with pytest.raises(AuthorizationError):
            await service.get_or_create_oauth_account(
                provider="google", provider_id="the-mailbox-owner", email=person.email
            )

        await service.consume_magic_link_token(await _mailed_link(db, person))
        account = await service.get_or_create_oauth_account(
            provider="google", provider_id="the-mailbox-owner", email=person.email
        )

        assert account.user.id == person.id
        assert person.oauth_id == "the-mailbox-owner"
        trail = (
            await db.execute(
                select(AppAdminAuditLog).where(AppAdminAuditLog.action == "user.email_verified")
            )
        ).scalars()
        assert [entry.details for entry in trail] == [
            {"method": "sign_in_link", "ended_earlier_access": True}
        ]

    async def test_a_confirmed_address_mails_no_link(self, db: AsyncSession):
        person = await _person(db, email_verified_at=datetime.now(UTC))

        mail = AsyncMock()
        with patch.object(account_mail_tasks, "get_email_service") as service:
            service.return_value.send_email_verification = mail
            await account_mail_tasks.send_address_proof(jobs.AddressProof(user_id=person.id))

        mail.assert_not_awaited()


class TestWhatConfirmsAnAddress:
    async def test_a_completed_password_reset(self, db: AsyncSession):
        person = await _person(db)
        token = create_password_reset_token(subject=str(person.id), credential_version=0)

        await UserService(db).confirm_password_reset(token, "a-new-password-1")

        await db.refresh(person)
        assert person.email_verified_at is not None

    async def test_a_provider_creating_the_account(self, db: AsyncSession):
        account = await UserService(db).get_or_create_oauth_account(
            provider="google", provider_id="new-person", email=f"{uuid.uuid4().hex}@acme.com"
        )

        assert account.is_new_user and account.user.email_verified_at is not None

    async def test_the_operator_vouching_for_an_account_they_made(self, db: AsyncSession):
        person = await _person(db)

        await UserService(db).prove_address(person, email=person.email, method="operator")

        await db.refresh(person)
        assert person.email_verified_at is not None
        assert (await UserService(db).authenticate(person.email, _PASSWORD)).id == person.id

    async def test_not_proof_of_an_address_the_account_no_longer_has(self, db: AsyncSession):
        person = await _person(db)

        await UserService(db).prove_address(
            person, email="an-earlier-address@acme.com", method="sign_in_link"
        )

        await db.refresh(person)
        assert person.email_verified_at is None

    async def test_registering_with_a_password_confirms_nothing(self, db: AsyncSession):
        user = await UserService(db).register(
            UserCreate(email=f"{uuid.uuid4().hex}@acme.com", password=_PASSWORD)
        )

        assert user.email_verified_at is None


@pytest.fixture
async def requires_confirmation(db: AsyncSession) -> None:
    await deployment_settings_repo.upsert(db, update_data={"email_confirmation_required": True})


@pytest.mark.usefixtures("one_transaction", "requires_confirmation")
class TestTheDefaultOrganization:
    """While the deployment requires confirmed addresses, a password account waits for
    its address before it joins. Without the requirement it joins at once
    (`test_email_confirmation_policy.py`)."""

    @pytest.mark.parametrize("domain", [None, "acme.com"])
    @pytest.mark.parametrize("proof", ["mail", "reset", "manual_link"])
    @pytest.mark.parametrize("role", ["admin", "viewer"])
    async def test_address_proof_preserves_the_invitation_instead_of_joining_as_a_member(
        self,
        db: AsyncSession,
        domain: str | None,
        proof: str,
        role: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        company = await _company(db)
        invite = await invitation_repo.create(
            db,
            organization_id=company.id,
            email=None,
            role="admin",
            invited_by_user_id=company.created_by_user_id,
            email_domain=domain,
            max_uses=1,
        )
        service = UserService(db)
        user = await service.register(
            UserCreate(
                email=f"{uuid.uuid4().hex}@acme.com",
                password=_PASSWORD,
                invitation_token=invite.token,
            )
        )
        invite.role = role
        await db.flush()
        revoke = service._revoke_credentials
        revocations = 0

        async def revoke_after_placement(person: User, *, reason: RevocationReason) -> None:
            nonlocal revocations
            assert person.pending_registration_invitation_id is None
            assert person.joins_default_on_confirmation is False
            assert await member_repo.get(db, organization_id=company.id, user_id=person.id) is None
            await db.refresh(invite)
            assert invite.used_count == 0
            revocations += 1
            await revoke(person, reason=reason)

        monkeypatch.setattr(service, "_revoke_credentials", revoke_after_placement)
        if proof == "mail":
            await service.consume_magic_link_token(await _mailed_link(db, user))
        elif proof == "reset":
            await service.confirm_password_reset(
                create_password_reset_token(
                    subject=str(user.id), credential_version=user.credential_version
                ),
                "a-replacement-password",
            )
        else:
            issued = await service.issue_magic_link_token(user.email)
            assert issued is not None
            await service.consume_magic_link_token(issued[1])

        assert await member_repo.get(db, organization_id=company.id, user_id=user.id) is None
        await service.prove_address(user, email=user.email, method="operator")
        await db.refresh(invite)
        assert invite.used_count == 0
        assert revocations == 1
        await InvitationService(db).accept(invite.token, user.id)
        membership = await member_repo.get(db, organization_id=company.id, user_id=user.id)
        assert membership is not None and membership.role == role
        await db.refresh(invite)
        assert invite.used_count == 1

    async def test_proof_uses_the_current_default_organization_and_keeps_the_invitation_separate(
        self, db: AsyncSession
    ) -> None:
        company = await _company(db)
        invite = await invitation_repo.create(
            db,
            organization_id=company.id,
            email=None,
            role="admin",
            invited_by_user_id=company.created_by_user_id,
        )
        service = UserService(db)
        user = await service.register(
            UserCreate(
                email=f"{uuid.uuid4().hex}@acme.com",
                password=_PASSWORD,
                invitation_token=invite.token,
            )
        )
        current_default = await _company(db)
        issued = await service.issue_magic_link_token(user.email)
        assert issued is not None
        await service.consume_magic_link_token(issued[1])

        current = await member_repo.get(db, organization_id=current_default.id, user_id=user.id)
        assert current is not None and current.role == "member"
        assert await member_repo.get(db, organization_id=company.id, user_id=user.id) is None
        await InvitationService(db).accept(invite.token, user.id)
        invited = await member_repo.get(db, organization_id=company.id, user_id=user.id)
        assert invited is not None and invited.role == "admin"

    @pytest.mark.parametrize(
        "changed", ["expired", "revoked", "revoked_elsewhere", "domain", "used"]
    )
    async def test_an_invitation_changed_before_proof_cannot_grant_its_role(
        self, db: AsyncSession, engine: AsyncEngine, changed: str
    ) -> None:
        company = await _company(db)
        invite = await invitation_repo.create(
            db,
            organization_id=company.id,
            email=None,
            role="admin",
            invited_by_user_id=company.created_by_user_id,
            email_domain="acme.com",
            max_uses=1,
        )
        service = UserService(db)
        user = await service.register(
            UserCreate(
                email=f"{uuid.uuid4().hex}@acme.com",
                password=_PASSWORD,
                invitation_token=invite.token,
            )
        )
        if changed == "expired":
            invite.expires_at = datetime.now(UTC) - timedelta(days=1)
        elif changed == "revoked":
            invite.status = "revoked"
        elif changed == "revoked_elsewhere":
            await db.commit()
            async with async_sessionmaker(engine)() as issuer:
                await issuer.execute(
                    update(Invitation).where(Invitation.id == invite.id).values(status="revoked")
                )
                await issuer.commit()
        elif changed == "domain":
            invite.email_domain = "elsewhere.com"
        else:
            invite.used_count = 1
        await db.flush()
        issued = await service.issue_magic_link_token(user.email)
        assert issued is not None
        await service.consume_magic_link_token(issued[1])

        membership = await member_repo.get(db, organization_id=company.id, user_id=user.id)
        assert membership is not None and membership.role == "member"

    async def test_waits_for_the_address_and_a_link_is_mailed_for_it(self, db: AsyncSession):
        company = await _company(db)

        user = await UserService(db).register(
            UserCreate(email=f"{uuid.uuid4().hex}@acme.com", password=_PASSWORD)
        )

        assert await member_repo.get(db, organization_id=company.id, user_id=user.id) is None
        assert await _proof_links(db, user) == 1

    async def test_is_joined_once_the_link_is_opened(self, db: AsyncSession):
        company = await _company(db)
        service = UserService(db)
        user = await service.register(
            UserCreate(email=f"{uuid.uuid4().hex}@acme.com", password=_PASSWORD)
        )

        await service.consume_magic_link_token(await _mailed_link(db, user))

        membership = await member_repo.get(db, organization_id=company.id, user_id=user.id)
        assert membership is not None and membership.role == "member"

    async def test_is_not_joined_when_the_deployment_has_closed_since(self, db: AsyncSession):
        company = await _company(db)
        service = UserService(db)
        user = await service.register(
            UserCreate(email=f"{uuid.uuid4().hex}@acme.com", password=_PASSWORD)
        )
        await deployment_settings_repo.upsert(db, update_data={"signup_mode": "invite_only"})

        await service.prove_address(user, email=user.email, method="sign_in_link")

        assert await member_repo.get(db, organization_id=company.id, user_id=user.id) is None

    async def test_an_invitation_defers_the_default_join_until_it_is_accepted(
        self, db: AsyncSession
    ):
        company = await _company(db)
        invite = await invitation_repo.create(
            db,
            organization_id=company.id,
            email=None,
            role="admin",
            invited_by_user_id=company.created_by_user_id,
        )
        service = UserService(db)

        user = await service.register(
            UserCreate(
                email=f"{uuid.uuid4().hex}@acme.com",
                password=_PASSWORD,
                invitation_token=invite.token,
            )
        )
        await service.prove_address(user, email=user.email, method="sign_in_link")

        assert await _proof_links(db, user) == 1
        assert await member_repo.get(db, organization_id=company.id, user_id=user.id) is None
        await db.refresh(invite)
        assert invite.used_count == 0

    async def test_a_provider_account_joins_at_once(self, db: AsyncSession):
        company = await _company(db)

        account = await UserService(db).get_or_create_oauth_account(
            provider="google", provider_id="new-person", email=f"{uuid.uuid4().hex}@acme.com"
        )

        membership = await member_repo.get(db, organization_id=company.id, user_id=account.user.id)
        assert membership is not None


class TestAnInvitationLinkLimitedToADomain:
    async def _link(self, db: AsyncSession) -> str:
        owner = await _person(db, email_verified_at=datetime.now(UTC))
        organization = await organization_repo.create(
            db, name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=owner.id
        )
        invite = await invitation_repo.create(
            db,
            organization_id=organization.id,
            email=None,
            invited_by_user_id=owner.id,
            email_domain="acme.com",
        )
        return invite.token

    async def test_does_not_admit_an_address_nobody_confirmed(self, db: AsyncSession):
        token = await self._link(db)
        person = await _person(db)

        with pytest.raises(AuthenticationError):
            await InvitationService(db).accept(token, person.id)

    async def test_admits_a_confirmed_address_at_its_domain(self, db: AsyncSession):
        token = await self._link(db)
        person = await _person(db, email_verified_at=datetime.now(UTC))

        invite = await InvitationService(db).accept(token, person.id)

        assert invite.organization_id is not None


@pytest.mark.usefixtures("one_transaction")
class TestWhatTheFirstConfirmationEnds:
    """Until the address is confirmed anybody could have registered it and set the password."""

    async def _registered_and_in_use(self, db: AsyncSession) -> tuple[User, str, uuid.UUID]:
        """A password account, signed in with it, holding a key: returns it, its refresh token
        and the key's id."""
        user = await UserService(db).register(
            UserCreate(email=f"{uuid.uuid4().hex}@acme.com", password=_PASSWORD)
        )
        refresh_token = uuid.uuid4().hex
        await SessionService(db).create_session(
            user.id, refresh_token, signed_in=True, method="password"
        )
        org = await _org(db, owner=user)
        key = await ApiKeyService(db).create(
            _ctx(user, org), ApiKeyCreate(name="deploy", scopes=[Perm.AGENTS_VIEW])
        )
        return user, refresh_token, key.id

    async def test_a_link_opened_away_from_that_password_ends_everything_before_it(
        self, db: AsyncSession
    ):
        user, earlier, key_id = await self._registered_and_in_use(db)
        service = UserService(db)

        used = await service.consume_magic_link_token(await _mailed_link(db, user))

        assert used.user.id == user.id and used.password_cleared is True
        with pytest.raises(AuthenticationError):
            await service.authenticate(user.email, _PASSWORD)
        assert await SessionService(db).validate_refresh_token(earlier) is None
        key = await db.get(ApiKey, key_id)
        assert key is not None and key.revoked_at is not None
        notices = await db.execute(
            select(BackgroundJob).where(BackgroundJob.kind == jobs.SEND_SECURITY_NOTICE.kind)
        )
        assert "earlier_access_ended" in {job.payload["event"] for job in notices.scalars()}
        account = await service.get_or_create_oauth_account(
            provider="google", provider_id="the-mailbox-owner", email=user.email
        )
        assert account.user.id == user.id

    async def test_a_link_opened_beside_that_password_keeps_it(self, db: AsyncSession):
        user, earlier, key_id = await self._registered_and_in_use(db)
        service = UserService(db)

        used = await service.consume_magic_link_token(
            await _mailed_link(db, user), current_refresh_token=earlier
        )

        assert used.password_cleared is False
        assert (await service.authenticate(user.email, _PASSWORD)).id == user.id
        assert await SessionService(db).validate_refresh_token(earlier) is not None
        key = await db.get(ApiKey, key_id)
        assert key is not None and key.revoked_at is None

    async def test_a_session_of_another_account_or_another_kind_keeps_nothing(
        self, db: AsyncSession
    ):
        user, _earlier, _key = await self._registered_and_in_use(db)
        other = await _person(db)
        elsewhere = uuid.uuid4().hex
        await SessionService(db).create_session(
            other.id, elsewhere, signed_in=True, method="password"
        )

        used = await UserService(db).consume_magic_link_token(
            await _mailed_link(db, user), current_refresh_token=elsewhere
        )

        assert used.password_cleared is True

    async def test_a_session_this_browser_opened_with_a_link_keeps_nothing(self, db: AsyncSession):
        user, _earlier, _key = await self._registered_and_in_use(db)
        by_link = uuid.uuid4().hex
        await SessionService(db).create_session(
            user.id, by_link, signed_in=True, method="sign_in_link"
        )

        used = await UserService(db).consume_magic_link_token(
            await _mailed_link(db, user), current_refresh_token=by_link
        )

        assert used.password_cleared is True

    async def test_a_reset_that_confirms_it_revokes_once(self, db: AsyncSession):
        user, _earlier, _key = await self._registered_and_in_use(db)
        token = create_password_reset_token(subject=str(user.id), credential_version=0)

        await UserService(db).confirm_password_reset(token, "a-new-password-1")

        revoked = (
            await db.execute(
                select(AppAdminAuditLog).where(
                    AppAdminAuditLog.action == "user.credentials_revoked",
                    AppAdminAuditLog.organization_id.is_(None),
                )
            )
        ).scalars()
        assert [entry.details["reason"] for entry in revoked] == ["address_confirmed"]

    async def test_a_provider_linked_before_the_upgrade_ends_it_at_its_next_sign_in(
        self, db: AsyncSession
    ):
        """A provider once attached itself to any password account with the same address."""
        user, earlier, key_id = await self._registered_and_in_use(db)
        user.oauth_provider, user.oauth_id = "google", "the-mailbox-owner"
        await db.flush()
        service = UserService(db)

        account = await service.get_or_create_oauth_account(
            provider="google", provider_id="the-mailbox-owner", email=user.email.upper()
        )

        assert account.user.id == user.id
        assert user.email_verified_at is not None
        assert user.hashed_password is None
        assert await SessionService(db).validate_refresh_token(earlier) is None
        key = await db.get(ApiKey, key_id)
        assert key is not None and key.revoked_at is not None
        again = await service.get_or_create_oauth_account(
            provider="google", provider_id="the-mailbox-owner", email=user.email
        )
        assert again.user.id == user.id

    async def test_a_provider_naming_another_address_confirms_nothing(self, db: AsyncSession):
        user, earlier, _key = await self._registered_and_in_use(db)
        user.oauth_provider, user.oauth_id = "google", "the-mailbox-owner"
        await db.flush()

        await UserService(db).get_or_create_oauth_account(
            provider="google", provider_id="the-mailbox-owner", email="moved@acme.com"
        )

        assert user.email_verified_at is None
        assert await SessionService(db).validate_refresh_token(earlier) is not None

    async def test_a_reset_that_confirms_it_ends_the_sessions_and_keys(self, db: AsyncSession):
        user, earlier, key_id = await self._registered_and_in_use(db)
        token = create_password_reset_token(subject=str(user.id), credential_version=0)

        await UserService(db).confirm_password_reset(token, "a-new-password-1")

        key = await db.get(ApiKey, key_id)
        assert key is not None and key.revoked_at is not None
        assert await SessionService(db).validate_refresh_token(earlier) is None
        assert (await UserService(db).authenticate(user.email, "a-new-password-1")).id == user.id
