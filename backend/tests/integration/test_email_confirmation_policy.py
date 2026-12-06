"""Whether an account with an unconfirmed address may use the deployment.

Off by default: a password account works from its first sign-in and joins the
default organization at once. With `email_confirmation_required` on, the same
account is refused at every way in until a sign-in link confirms its address,
except an application administrator. Against a real database.
"""

import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlsplit

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select, text
from sqlalchemy import update as sql_update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.api import deps
from app.core.config import settings
from app.core.exceptions import BadRequestError, EmailConfirmationRequiredError
from app.core.permissions import Perm
from app.core.security import get_password_hash
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.background_job import BackgroundJob
from app.db.models.organization import Organization
from app.db.models.user import User
from app.main import app
from app.repositories import deployment_settings_repo, member_repo, organization_repo, user_repo
from app.schemas.api_key import ApiKeyCreate
from app.schemas.deployment_settings import DeploymentSettingsUpdate
from app.schemas.user import UserCreate
from app.services import deployment_settings as deployment_settings_module
from app.services import user as user_module
from app.services.api_key import ApiKeyService
from app.services.deployment_settings import DeploymentSettingsService
from app.services.email.providers.base import EmailMessage, SendResult
from app.services.email.service import EmailService
from app.services.user import UserService
from app.worker import jobs
from app.worker.tasks import account_mail_tasks
from tests.integration.test_workflow_exposures import _ctx, _org

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_PASSWORD = "the-right-password"


@pytest.fixture
def one_transaction(db: AsyncSession, monkeypatch: pytest.MonkeyPatch) -> None:
    """A link queued in a session of its own uses the test's, so it is seen and rolled back."""

    @asynccontextmanager
    async def same_session() -> AsyncIterator[AsyncSession]:
        yield db

    monkeypatch.setattr(user_module, "get_db_context", same_session)


@pytest.fixture
async def api(db: AsyncSession) -> AsyncIterator[AsyncClient]:
    app.dependency_overrides[deps.get_db_session] = lambda: db
    app.dependency_overrides[deps.get_redis] = lambda: MagicMock()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


def _url(path: str) -> str:
    return f"{settings.API_V1_STR}{path}"


async def _require(db: AsyncSession, required: bool = True) -> None:
    await deployment_settings_repo.upsert(db, update_data={"email_confirmation_required": required})


async def _person(db: AsyncSession, *, confirmed: bool = False, app_admin: bool = False) -> User:
    return await user_repo.create(
        db,
        email=f"{uuid.uuid4().hex}@acme.com",
        hashed_password=get_password_hash(_PASSWORD),
        is_app_admin=app_admin,
        email_verified_at=datetime.now(UTC) if confirmed else None,
    )


async def _company(db: AsyncSession) -> Organization:
    founder = await _person(db, confirmed=True)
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


async def _proof_links(db: AsyncSession, user: User) -> int:
    rows = await db.execute(
        select(BackgroundJob).where(BackgroundJob.kind == jobs.SEND_ADDRESS_PROOF.kind)
    )
    return sum(1 for job in rows.scalars() if job.payload.get("user_id") == str(user.id))


async def _signed_in(api: AsyncClient, user: User) -> dict[str, str]:
    response = await api.post(
        _url("/auth/login"), data={"username": user.email, "password": _PASSWORD}
    )
    assert response.status_code == 200, response.text
    return response.json()


class TestByDefault:
    async def test_registering_joins_the_default_organization_at_once(self, db: AsyncSession):
        company = await _company(db)

        user = await UserService(db).register(
            UserCreate(email=f"{uuid.uuid4().hex}@acme.com", password=_PASSWORD)
        )

        assert user.email_verified_at is None
        assert await member_repo.get(db, organization_id=company.id, user_id=user.id)
        assert await _proof_links(db, user) == 0

    async def test_an_unconfirmed_account_signs_in_and_uses_the_api(
        self, db: AsyncSession, api: AsyncClient
    ):
        user = await _person(db)

        tokens = await _signed_in(api, user)
        me = await api.get(
            _url("/users/me"), headers={"Authorization": f"Bearer {tokens['access_token']}"}
        )

        assert me.status_code == 200

    async def test_an_account_left_waiting_joins_when_it_next_signs_in(self, db: AsyncSession):
        company = await _company(db)
        await _require(db)
        service = UserService(db)
        user = await service.register(
            UserCreate(email=f"{uuid.uuid4().hex}@acme.com", password=_PASSWORD)
        )
        await _require(db, False)

        await service.authenticate(user.email, _PASSWORD)

        assert await member_repo.get(db, organization_id=company.id, user_id=user.id)
        assert user.joins_default_on_confirmation is False

    async def test_the_waiting_placement_is_taken_once(self, db: AsyncSession):
        await _company(db)
        await _require(db)
        user = await UserService(db).register(
            UserCreate(email=f"{uuid.uuid4().hex}@acme.com", password=_PASSWORD)
        )

        assert await user_repo.claim_default_placement(db, user_id=user.id) is True
        assert await user_repo.claim_default_placement(db, user_id=user.id) is False

    async def test_the_administrator_reads_it_off(self, db: AsyncSession):
        assert (await DeploymentSettingsService(db).read()).email_confirmation_required is False


@pytest.mark.usefixtures("one_transaction")
class TestWhenRequired:
    async def test_registering_waits_for_the_address_and_mails_a_link(self, db: AsyncSession):
        company = await _company(db)
        await _require(db)

        user = await UserService(db).register(
            UserCreate(email=f"{uuid.uuid4().hex}@acme.com", password=_PASSWORD)
        )

        assert await member_repo.get(db, organization_id=company.id, user_id=user.id) is None
        assert user.joins_default_on_confirmation is True
        assert await _proof_links(db, user) == 1

    async def test_a_registration_with_no_default_organization_still_mails_a_link(
        self, db: AsyncSession
    ):
        await _person(db, confirmed=True, app_admin=True)
        await _require(db)

        user = await UserService(db).register(
            UserCreate(email=f"{uuid.uuid4().hex}@acme.com", password=_PASSWORD)
        )

        assert user.joins_default_on_confirmation is False
        assert await _proof_links(db, user) == 1

    async def test_a_password_sign_in_is_refused_and_mails_a_link(self, db: AsyncSession):
        user = await _person(db)
        await _require(db)

        with pytest.raises(EmailConfirmationRequiredError) as refused:
            await UserService(db).authenticate(user.email, _PASSWORD)

        assert refused.value.code == "EMAIL_CONFIRMATION_REQUIRED"
        assert await _proof_links(db, user) == 1

    async def test_a_link_still_being_sent_is_not_sent_again(self, db: AsyncSession):
        user = await _person(db)
        await _require(db)
        with pytest.raises(EmailConfirmationRequiredError):
            await UserService(db).authenticate(user.email, _PASSWORD)
        await db.execute(
            sql_update(BackgroundJob)
            .where(BackgroundJob.kind == jobs.SEND_ADDRESS_PROOF.kind)
            .values(status="running")
        )

        with pytest.raises(EmailConfirmationRequiredError):
            await UserService(db).authenticate(user.email, _PASSWORD)

        assert await _proof_links(db, user) == 1

    async def test_a_wrong_password_is_refused_as_one_and_mails_nothing(self, db: AsyncSession):
        user = await _person(db)
        await _require(db)

        with pytest.raises(Exception) as refused:
            await UserService(db).authenticate(user.email, "not-the-password")

        assert not isinstance(refused.value, EmailConfirmationRequiredError)
        assert await _proof_links(db, user) == 0

    async def test_the_link_confirms_the_address_and_lets_the_account_in(self, db: AsyncSession):
        user = await _person(db)
        await _require(db)
        service = UserService(db)

        await service.prove_address(user, email=user.email, method="sign_in_link")

        assert (await service.authenticate(user.email, _PASSWORD)).id == user.id

    async def test_an_application_administrator_is_never_held_back(self, db: AsyncSession):
        admin = await _person(db, app_admin=True)
        await _require(db)

        assert (await UserService(db).authenticate(admin.email, _PASSWORD)).id == admin.id

    async def test_a_confirmed_account_is_not_held_back(self, db: AsyncSession):
        user = await _person(db, confirmed=True)
        await _require(db)

        assert (await UserService(db).authenticate(user.email, _PASSWORD)).id == user.id

    async def test_the_administrator_reads_it_on(self, db: AsyncSession):
        await _require(db)

        assert (await DeploymentSettingsService(db).read()).email_confirmation_required is True


@pytest.mark.usefixtures("one_transaction")
class TestAnAccountAlreadySignedInWhenItIsTurnedOn:
    async def test_its_access_token_and_refresh_are_refused(
        self, db: AsyncSession, api: AsyncClient
    ):
        user = await _person(db)
        tokens = await _signed_in(api, user)
        await _require(db)

        me = await api.get(
            _url("/users/me"), headers={"Authorization": f"Bearer {tokens['access_token']}"}
        )
        refreshed = await api.post(
            _url("/auth/refresh"), json={"refresh_token": tokens["refresh_token"]}
        )

        assert me.status_code == 403
        assert me.json()["error"]["code"] == "EMAIL_CONFIRMATION_REQUIRED"
        assert refreshed.status_code == 403
        assert refreshed.json()["error"]["code"] == "EMAIL_CONFIRMATION_REQUIRED"

    async def test_a_key_it_issued_is_refused(self, db: AsyncSession):
        user = await _person(db)
        org = await _org(db, owner=user)
        key = await ApiKeyService(db).create(
            _ctx(user, org), ApiKeyCreate(name="deploy", scopes=[Perm.AGENTS_VIEW])
        )
        await _require(db)

        with pytest.raises(EmailConfirmationRequiredError):
            await ApiKeyService(db).authenticate(key.key)

    async def test_a_run_it_had_already_started_keeps_its_platform_credential(
        self, db: AsyncSession
    ):
        user = await _person(db)
        org = await _org(db, owner=user)
        credential = await ApiKeyService(db).issue_for_run(_ctx(user, org))
        assert credential is not None
        await _require(db)

        assert (await ApiKeyService(db).authenticate(credential)).user.id == user.id

    async def test_a_key_works_again_once_the_address_is_confirmed(self, db: AsyncSession):
        user = await _person(db)
        org = await _org(db, owner=user)
        key = await ApiKeyService(db).create(
            _ctx(user, org), ApiKeyCreate(name="deploy", scopes=[Perm.AGENTS_VIEW])
        )
        await _require(db)
        await UserService(db).prove_address(user, email=user.email, method="sign_in_link")

        assert (await ApiKeyService(db).authenticate(key.key)).user.id == user.id


class RecordingMailRelay:
    delivers = True

    def __init__(self, *, accepts: bool = True) -> None:
        self.accepts = accepts
        self.messages: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> SendResult:
        self.messages.append(message)
        return SendResult(provider_message_id="test-message", accepted=self.accepts)


class TestTurningItOn:
    async def test_policy_check_reads_the_last_committed_setting(
        self, db: AsyncSession, engine: AsyncEngine
    ) -> None:
        await deployment_settings_repo.upsert(db, update_data={"email_confirmation_required": True})
        await db.commit()

        async with AsyncSession(engine) as editor, AsyncSession(engine) as reader:
            await deployment_settings_repo.upsert(
                editor, update_data={"email_confirmation_required": False}
            )
            await reader.execute(text("SET LOCAL lock_timeout = '100ms'"))
            with pytest.raises(DBAPIError) as waiting:
                await deployment_settings_repo.get(reader, for_update=True)
            assert getattr(waiting.value.orig, "sqlstate", None) == "55P03"
            await reader.rollback()

            await editor.commit()
            row = await deployment_settings_repo.get(reader, for_update=True)
            assert row is not None and row.email_confirmation_required is False

    async def test_is_refused_where_no_mail_is_delivered(self, db: AsyncSession):
        admin = await _person(db, confirmed=True, app_admin=True)

        with (
            patch("app.services.deployment_settings.get_email_service") as mail,
            pytest.raises(BadRequestError) as refused,
        ):
            mail.return_value.delivers = False
            await DeploymentSettingsService(db).update(
                actor_user_id=admin.id,
                data=DeploymentSettingsUpdate(email_confirmation_required=True),
            )

        assert refused.value.details is not None
        assert [problem["field"] for problem in refused.value.details["fields"]] == [
            "email_confirmation_required"
        ]

    async def test_is_refused_when_the_relay_rejects_the_test(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        admin = await _person(db, confirmed=True, app_admin=True)
        relay = RecordingMailRelay(accepts=False)
        monkeypatch.setattr(
            deployment_settings_module, "get_email_service", lambda: EmailService(relay)
        )
        service = DeploymentSettingsService(db)

        with pytest.raises(BadRequestError, match="did not accept"):
            async with db.begin_nested():
                await service.update(
                    actor_user_id=admin.id,
                    data=DeploymentSettingsUpdate(email_confirmation_required=True),
                )

        assert [mail.to for mail in relay.messages] == [[admin.email]]
        assert (await service.read()).email_confirmation_required is False

    async def test_requires_an_enabled_sign_in_link_route(
        self, db: AsyncSession, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        admin = await _person(db, confirmed=True, app_admin=True)
        monkeypatch.setattr(
            deployment_settings_module, "configured_sign_in_providers", lambda _: ["oidc"]
        )
        service = DeploymentSettingsService(db)
        await service.update(
            actor_user_id=admin.id, data=DeploymentSettingsUpdate(password_sign_in_enabled=False)
        )

        with pytest.raises(BadRequestError, match="emailed sign-in link"):
            await service.update(
                actor_user_id=admin.id,
                data=DeploymentSettingsUpdate(email_confirmation_required=True),
            )

    async def test_notification_and_confirmation_share_the_working_relay(
        self, db: AsyncSession, api: AsyncClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        admin = await _person(db, confirmed=True, app_admin=True)
        company = await _company(db)
        relay = RecordingMailRelay()
        mail = EmailService(relay)
        monkeypatch.setattr(deployment_settings_module, "get_email_service", lambda: mail)
        monkeypatch.setattr(account_mail_tasks, "get_email_service", lambda: mail)

        @asynccontextmanager
        async def worker_db() -> AsyncIterator[AsyncSession]:
            yield db

        monkeypatch.setattr(account_mail_tasks, "get_db_context", worker_db)
        service = DeploymentSettingsService(db)
        policy = DeploymentSettingsUpdate(email_confirmation_required=True)
        saved = await service.update(actor_user_id=admin.id, data=policy)
        assert saved.email_confirmation_required is True
        await service.update(actor_user_id=admin.id, data=policy)
        [test_mail] = relay.messages
        assert test_mail.to == [admin.email]
        assert "Test email for address confirmation" in test_mail.subject

        user = await UserService(db).register(
            UserCreate(email=f"{uuid.uuid4().hex}@acme.com", password=_PASSWORD)
        )
        assert await _proof_links(db, user) == 1
        assert await member_repo.get(db, organization_id=company.id, user_id=user.id) is None
        await account_mail_tasks.send_address_proof(jobs.AddressProof(user_id=user.id))

        verification = relay.messages[-1]
        assert verification.to == [user.email]
        url = re.search(r"https?://[^\s]+/auth/magic-link\?token=[^\s]+", verification.text)
        assert url is not None
        (token,) = parse_qs(urlsplit(url[0]).query)["token"]
        response = await api.post(_url("/auth/magic-link/verify"), json={"token": token})

        assert response.status_code == 200, response.text
        assert user.email_verified_at is not None
        assert await member_repo.get(db, organization_id=company.id, user_id=user.id)

    async def test_turning_it_off_needs_no_mail(self, db: AsyncSession):
        admin = await _person(db, confirmed=True, app_admin=True)
        await _require(db)

        with patch("app.services.deployment_settings.get_email_service") as mail:
            mail.return_value.delivers = False
            saved = await DeploymentSettingsService(db).update(
                actor_user_id=admin.id,
                data=DeploymentSettingsUpdate(email_confirmation_required=False),
            )

        assert saved.email_confirmation_required is False


async def _audited(db: AsyncSession, action: str) -> list[AppAdminAuditLog]:
    rows = await db.execute(select(AppAdminAuditLog).where(AppAdminAuditLog.action == action))
    return list(rows.scalars())


@pytest.mark.usefixtures("one_transaction")
class TestAnAdministratorMarkingAnAddress:
    async def _as(self, api: AsyncClient, user: User) -> dict[str, str]:
        tokens = await _signed_in(api, user)
        return {"Authorization": f"Bearer {tokens['access_token']}"}

    async def _mark(
        self, api: AsyncClient, headers: dict[str, str], user: User, confirmed: bool
    ) -> int:
        response = await api.put(
            _url(f"/admin/users/{user.id}/email-confirmation"),
            json={"confirmed": confirmed},
            headers=headers,
        )
        return response.status_code

    async def test_confirming_lets_a_held_back_account_in_and_is_audited(
        self, db: AsyncSession, api: AsyncClient
    ):
        admin = await _person(db, confirmed=True, app_admin=True)
        person = await _person(db)
        await _require(db)

        assert await self._mark(api, await self._as(api, admin), person, True) == 204

        await db.refresh(person)
        assert person.email_verified_at is not None
        assert (await UserService(db).authenticate(person.email, _PASSWORD)).id == person.id
        [entry] = await _audited(db, "admin.user.email_confirmation")
        assert entry.actor_user_id == admin.id
        assert entry.target_id == str(person.id)
        assert entry.details == {"confirmed": True}
        [proof] = await _audited(db, "user.email_verified")
        assert proof.actor_user_id == admin.id
        assert proof.details["method"] == "administrator"
        assert proof.details["ended_earlier_access"] is False

    async def test_confirming_ends_nothing_the_account_had(
        self, db: AsyncSession, api: AsyncClient
    ):
        admin = await _person(db, confirmed=True, app_admin=True)
        person = await _person(db)
        tokens = await _signed_in(api, person)

        await self._mark(api, await self._as(api, admin), person, True)

        await db.refresh(person)
        assert person.hashed_password is not None
        refreshed = await api.post(
            _url("/auth/refresh"), json={"refresh_token": tokens["refresh_token"]}
        )
        assert refreshed.status_code == 200

    async def test_confirming_joins_the_default_organization_it_waited_for(
        self, db: AsyncSession, api: AsyncClient
    ):
        company = await _company(db)
        admin = await _person(db, confirmed=True, app_admin=True)
        await _require(db)
        person = await UserService(db).register(
            UserCreate(email=f"{uuid.uuid4().hex}@acme.com", password=_PASSWORD)
        )

        await self._mark(api, await self._as(api, admin), person, True)

        assert await member_repo.get(db, organization_id=company.id, user_id=person.id)

    async def test_unconfirming_makes_the_next_link_a_first_proof_again(
        self, db: AsyncSession, api: AsyncClient
    ):
        admin = await _person(db, confirmed=True, app_admin=True)
        person = await _person(db, confirmed=True)

        assert await self._mark(api, await self._as(api, admin), person, False) == 204

        await db.refresh(person)
        assert person.email_verified_at is None
        [entry] = await _audited(db, "admin.user.email_confirmation")
        assert entry.details == {"confirmed": False}
        assert await UserService(db).prove_address(
            person, email=person.email, method="sign_in_link", keeps_access=False
        )

    async def test_a_member_who_is_not_an_administrator_is_refused(
        self, db: AsyncSession, api: AsyncClient
    ):
        member = await _person(db, confirmed=True)
        person = await _person(db)

        assert await self._mark(api, await self._as(api, member), person, True) == 403

        await db.refresh(person)
        assert person.email_verified_at is None
        assert await _audited(db, "admin.user.email_confirmation") == []

    async def test_the_users_list_says_who_is_unconfirmed(self, db: AsyncSession):
        person = await _person(db)

        listed = await UserService(db).admin_list_with_counts(
            skip=0, limit=50, search=person.email, sort_by="created_at", sort_dir="desc"
        )

        assert [item.email_verified_at for item in listed.items] == [None]
