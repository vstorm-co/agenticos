"""Credential revocation is explicit; recovering an account ends sessions unless asked.

The account's keys, connected applications, linked chat accounts and automations
survive password recovery by default, and the console then shows them once. The
person may revoke them in the same request, or separately at any time, in every
organization, through the real routes, against real rows.
"""

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.api.routes.v1 import auth as auth_routes
from app.api.routes.v1 import users as users_routes
from app.core.config import settings
from app.core.exceptions import AppException
from app.core.permissions import AuthContext, Perm
from app.core.security import (
    create_access_token,
    create_password_reset_token,
    get_password_hash,
    verify_password,
)
from app.db.models.agent import Agent, AgentVersion
from app.db.models.agent_trigger import AgentTrigger
from app.db.models.api_key import ApiKey
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.main import app
from app.repositories import channel_identity_repo, oauth_repo, session_repo
from app.schemas.api_key import ApiKeyCreate
from app.services import credential_revocation as revocation_module
from app.services.api_key import ApiKeyService
from app.services.credential_revocation import CredentialRevocationService
from app.services.session import hash_token

pytestmark = [pytest.mark.anyio, pytest.mark.security]

_PASSWORD = "the-right-password"


@pytest.fixture
async def api(db: AsyncSession) -> AsyncIterator[AsyncClient]:
    app.dependency_overrides[deps.get_db_session] = lambda: db
    app.dependency_overrides[deps.get_redis] = lambda: MagicMock()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


def _url(path: str) -> str:
    return f"{settings.API_V1_STR}{path}"


async def _person(db: AsyncSession) -> User:
    user = User(
        email=f"{uuid.uuid4().hex}@example.com",
        hashed_password=get_password_hash(_PASSWORD),
        is_active=True,
    )
    db.add(user)
    await db.flush()
    return user


async def _organization(db: AsyncSession, owner: User, name: str) -> Organization:
    organization = Organization(
        name=name, slug=f"{name.lower()}-{uuid.uuid4().hex[:8]}", created_by_user_id=owner.id
    )
    db.add(organization)
    await db.flush()
    db.add(OrganizationMember(organization_id=organization.id, user_id=owner.id, role="owner"))
    await db.flush()
    return organization


async def _agent(db: AsyncSession, organization: Organization) -> Agent:
    agent = Agent(
        organization_id=organization.id,
        slug=f"a-{uuid.uuid4().hex[:8]}",
        name="Triage",
        draft_spec={"name": "Triage"},
    )
    db.add(agent)
    await db.flush()
    version = AgentVersion(
        organization_id=organization.id, agent_id=agent.id, version=1, spec={"name": "Triage"}
    )
    db.add(version)
    await db.flush()
    agent.current_version_id = version.id
    await db.flush()
    return agent


def _event(agent: Agent, creator: User, **overrides: object) -> AgentTrigger:
    fields: dict[str, object] = {
        "organization_id": agent.organization_id,
        "agent_id": agent.id,
        "created_by_user_id": creator.id,
        "is_active": True,
        "trigger_type": "event",
        "schedule_kind": "interval",
        "event_source": "github",
        "event_config": {},
        "event_secret_encrypted": "sealed-ciphertext",
        "secret_key_version": 1,
        "prompt": "triage the issue",
        "runs_as_creator": True,
        "name": "Issue triage",
    }
    fields.update(overrides)
    return AgentTrigger(**fields)


async def _key(db: AsyncSession, organization: Organization, user: User) -> str:
    ctx = AuthContext(user_id=user.id, organization_id=organization.id, role="owner")
    created = await ApiKeyService(db).create(
        ctx, ApiKeyCreate(name="script", scopes=[Perm.AGENTS_VIEW])
    )
    return created.key


@dataclass
class World:
    person: User
    bystander: User
    acme: Organization
    globex: Organization
    acme_key: str
    globex_key: str
    bystander_key: str
    grant_id: uuid.UUID
    identity_id: uuid.UUID
    bystander_identity_id: uuid.UUID
    signed: AgentTrigger
    scheduled: AgentTrigger
    not_as_them: AgentTrigger


@pytest.fixture
async def world(db: AsyncSession) -> World:
    person = await _person(db)
    bystander = await _person(db)
    acme = await _organization(db, person, "Acme")
    globex = await _organization(db, bystander, "Globex")
    db.add(OrganizationMember(organization_id=globex.id, user_id=person.id, role="admin"))
    db.add(OrganizationMember(organization_id=acme.id, user_id=bystander.id, role="member"))
    await db.flush()

    acme_key = await _key(db, acme, person)
    globex_key = await _key(db, globex, person)
    bystander_key = await _key(db, globex, bystander)
    await ApiKeyService(db).issue_for_run(
        AuthContext(user_id=person.id, organization_id=acme.id, role="owner")
    )

    await oauth_repo.create_client(
        db, client_id="claude-desktop", info={"client_name": "Claude Desktop"}
    )
    grant = await oauth_repo.create_grant(
        db,
        client_id="claude-desktop",
        user_id=person.id,
        organization_id=acme.id,
        scopes=["agents:view"],
    )
    db.add(
        ApiKey(
            organization_id=acme.id,
            user_id=person.id,
            name="Claude Desktop",
            prefix=f"aos_{uuid.uuid4().hex[:8]}",
            key_hash=uuid.uuid4().hex,
            scopes=["agents:view"],
            oauth_grant_id=grant.id,
        )
    )
    identity = await channel_identity_repo.get_or_create(
        db,
        platform="telegram",
        platform_user_id="4242",
        platform_username="someone",
        user_id=person.id,
    )
    theirs = await channel_identity_repo.get_or_create(
        db, platform="telegram", platform_user_id="777", user_id=bystander.id
    )

    agent = await _agent(db, acme)
    signed = _event(agent, person)
    scheduled = _event(
        agent,
        person,
        trigger_type="schedule",
        event_source=None,
        event_secret_encrypted=None,
        secret_key_version=None,
        interval_seconds=3600,
        next_fire_at=datetime.now(UTC) + timedelta(hours=1),
    )
    not_as_them = _event(agent, person, runs_as_creator=False)
    db.add_all([signed, scheduled, not_as_them])
    await db.flush()
    return World(
        person=person,
        bystander=bystander,
        acme=acme,
        globex=globex,
        acme_key=acme_key,
        globex_key=globex_key,
        bystander_key=bystander_key,
        grant_id=grant.id,
        identity_id=identity.id,
        bystander_identity_id=theirs.id,
        signed=signed,
        scheduled=scheduled,
        not_as_them=not_as_them,
    )


async def _signed_in(db: AsyncSession, user: User) -> dict[str, str]:
    row = await session_repo.create(
        db,
        user_id=user.id,
        refresh_token_hash=hash_token(uuid.uuid4().hex),
        expires_at=datetime.now(UTC) + timedelta(days=1),
        authenticated_at=datetime.now(UTC),
    )
    return {"Authorization": f"Bearer {create_access_token(str(user.id), sid=str(row.id))}"}


async def _works(api: AsyncClient, key: str) -> bool:
    response = await api.get(_url("/agents"), headers={"Authorization": f"Bearer {key}"})
    return response.status_code == 200


async def _assert_integrations_remain(db: AsyncSession, api: AsyncClient, world: World) -> None:
    assert await _works(api, world.acme_key)
    assert await _works(api, world.globex_key)
    grant = await oauth_repo.get_grant(db, world.grant_id)
    assert grant is not None
    await db.refresh(grant)
    assert grant.revoked_at is None
    identity = await channel_identity_repo.get_by_id(db, world.identity_id)
    assert identity is not None
    await db.refresh(identity)
    assert identity.user_id == world.person.id
    await db.refresh(world.signed)
    await db.refresh(world.scheduled)
    assert world.signed.is_active is True
    assert world.signed.event_secret_encrypted == "sealed-ciphertext"
    assert world.scheduled.is_active is True


class TestWhatIsListed:
    async def test_everything_acting_as_the_person_in_every_organization(
        self, db: AsyncSession, world: World
    ) -> None:
        listed = await CredentialRevocationService(db).list_for(world.person.id)

        by_kind = sorted((item.kind, item.name, item.organization_name) for item in listed.items)
        assert by_kind == [
            ("api_key", "script", "Acme"),
            ("api_key", "script", "Globex"),
            ("chat_account", "someone", None),
            ("connected_app", "Claude Desktop", "Acme"),
            ("routine_secret", "Issue triage", "Acme"),
        ]
        assert listed.total == 5

    async def test_a_revoked_or_expired_key_is_not_listed(
        self, db: AsyncSession, world: World
    ) -> None:
        keys = (
            (
                await db.execute(
                    select(ApiKey).where(ApiKey.user_id == world.person.id, ApiKey.name == "script")
                )
            )
            .scalars()
            .all()
        )
        keys[0].revoked_at = datetime.now(UTC)
        keys[1].expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await db.flush()

        listed = await CredentialRevocationService(db).list_for(world.person.id)

        assert [item for item in listed.items if item.kind == "api_key"] == []

    async def test_the_route_lists_them_for_the_signed_in_person(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        response = await api.get(
            _url("/users/me/credentials"), headers=await _signed_in(db, world.person)
        )

        assert response.status_code == 200
        assert response.json()["total"] == 5


class TestRevokingEverything:
    async def test_keys_apps_chat_accounts_and_routine_secrets_all_end(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        before = world.signed.event_secret_encrypted

        revoked = await CredentialRevocationService(db).revoke_all(
            world.person.id, reason="requested", actor_user_id=world.person.id
        )

        assert revoked.model_dump() == {
            "api_keys": 2,
            "connected_apps": 1,
            "chat_accounts": 1,
            "routine_secrets": 1,
            "workflow_secrets": 0,
            "event_sources": 0,
            "source_subscriptions": 0,
        }
        assert not await _works(api, world.acme_key)
        assert not await _works(api, world.globex_key)
        grant = await oauth_repo.get_grant(db, world.grant_id)
        assert grant is not None and grant.revoked_at is not None
        under_grant = (
            await db.execute(select(ApiKey).where(ApiKey.oauth_grant_id == world.grant_id))
        ).scalar_one()
        assert under_grant.revoked_at is not None
        identity = await channel_identity_repo.get_by_id(db, world.identity_id)
        assert identity is not None and identity.user_id is None
        assert world.signed.event_secret_encrypted != before
        assert world.signed.is_active is True

    async def test_what_is_not_theirs_or_holds_no_secret_is_left_alone(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        await CredentialRevocationService(db).revoke_all(
            world.person.id, reason="requested", actor_user_id=world.person.id
        )

        assert await _works(api, world.bystander_key)
        theirs = await channel_identity_repo.get_by_id(db, world.bystander_identity_id)
        assert theirs is not None and theirs.user_id == world.bystander.id
        assert world.scheduled.is_active is True
        assert world.not_as_them.event_secret_encrypted == "sealed-ciphertext"
        internal = (
            await db.execute(
                select(ApiKey).where(ApiKey.user_id == world.person.id, ApiKey.internal.is_(True))
            )
        ).scalar_one()
        assert internal.revoked_at is None

    async def test_each_organization_and_the_person_are_told(
        self, db: AsyncSession, world: World
    ) -> None:
        await CredentialRevocationService(db).revoke_all(
            world.person.id, reason="password_changed", actor_user_id=world.person.id
        )

        entries = (
            (
                await db.execute(
                    select(AppAdminAuditLog).where(
                        AppAdminAuditLog.action == "user.credentials_revoked"
                    )
                )
            )
            .scalars()
            .all()
        )
        by_org = {entry.organization_id: entry.details for entry in entries}
        assert by_org[world.acme.id] == {
            "reason": "password_changed",
            "api_keys": 1,
            "connected_apps": 1,
            "routine_secrets": 1,
        }
        assert by_org[world.globex.id] == {"reason": "password_changed", "api_keys": 1}
        assert by_org[None] == {
            "reason": "password_changed",
            "api_keys": 2,
            "connected_apps": 1,
            "chat_accounts": 1,
            "routine_secrets": 1,
            "workflow_secrets": 0,
            "event_sources": 0,
            "source_subscriptions": 0,
        }

    async def test_a_routine_its_creator_can_no_longer_run_is_paused(
        self, db: AsyncSession, world: World
    ) -> None:
        membership = (
            await db.execute(
                select(OrganizationMember).where(
                    OrganizationMember.organization_id == world.acme.id,
                    OrganizationMember.user_id == world.person.id,
                )
            )
        ).scalar_one()
        await db.delete(membership)
        await db.flush()

        await CredentialRevocationService(db).revoke_all(
            world.person.id, reason="requested", actor_user_id=world.person.id
        )

        assert world.signed.is_active is False
        assert world.signed.event_secret_encrypted == "sealed-ciphertext"

    async def test_a_routine_whose_secret_cannot_be_replaced_is_paused(
        self, db: AsyncSession, world: World, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        refusing = MagicMock()
        refusing.return_value.rotate_secret = AsyncMock(side_effect=AppException("no"))
        monkeypatch.setattr(revocation_module, "AgentTriggerService", refusing)

        revoked = await CredentialRevocationService(db).revoke_all(
            world.person.id, reason="requested", actor_user_id=world.person.id
        )

        assert revoked.routine_secrets == 1
        assert world.signed.is_active is False

    async def test_the_route_revokes_for_the_signed_in_person(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        response = await api.post(
            _url("/users/me/credentials/revoke"), headers=await _signed_in(db, world.person)
        )

        assert response.status_code == 200
        assert response.json()["api_keys"] == 2
        assert not await _works(api, world.acme_key)

    async def test_an_impersonation_cannot_revoke_for_the_person(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        with patch.object(users_routes, "current_impersonation", return_value=object()):
            response = await api.post(
                _url("/users/me/credentials/revoke"), headers=await _signed_in(db, world.person)
            )

        assert response.status_code == 403
        assert await _works(api, world.acme_key)


class TestRecoveringTheAccount:
    async def test_changing_the_password_keeps_integrations_and_ends_old_sessions(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        previous_session = await _signed_in(db, world.person)
        before = await CredentialRevocationService(db).list_for(world.person.id)
        changed = await api.post(
            _url("/auth/password/change"),
            json={"current_password": _PASSWORD, "new_password": "a-replacement-password"},
            headers=previous_session,
        )

        assert changed.status_code == 200
        assert (await api.get(_url("/users/me"), headers=previous_session)).status_code == 401
        replacement = {"Authorization": f"Bearer {changed.json()['access_token']}"}
        assert (await api.get(_url("/users/me"), headers=replacement)).status_code == 200
        assert await CredentialRevocationService(db).list_for(world.person.id) == before
        await _assert_integrations_remain(db, api, world)

    async def test_resetting_the_password_keeps_integrations_and_ends_old_sessions(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        world.person.email_verified_at = datetime.now(UTC)
        previous_session = await _signed_in(db, world.person)
        before = await CredentialRevocationService(db).list_for(world.person.id)
        token = create_password_reset_token(
            subject=str(world.person.id), credential_version=world.person.credential_version
        )
        response = await api.post(
            _url("/auth/password-reset/confirm"),
            json={"token": token, "new_password": "a-reset-password"},
        )

        assert response.status_code == 200
        assert (await api.get(_url("/users/me"), headers=previous_session)).status_code == 401
        assert await CredentialRevocationService(db).list_for(world.person.id) == before
        await _assert_integrations_remain(db, api, world)

    async def test_signing_out_everywhere_ends_sessions_only(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        response = await api.delete(_url("/sessions"), headers=await _signed_in(db, world.person))

        assert response.status_code == 200
        assert await _works(api, world.acme_key)


async def _review_at(db: AsyncSession, user: User) -> datetime | None:
    await db.refresh(user)
    return user.credential_review_at


async def _password_changed(db: AsyncSession, user: User, password: str) -> bool:
    await db.refresh(user)
    return user.hashed_password is not None and verify_password(password, user.hashed_password)


def _secrets_absent(text: str, world: World) -> bool:
    return world.acme_key not in text and world.globex_key not in text


class TestChoosingAtRecovery:
    """Recovery keeps integrations by default; the person may end them in the same request."""

    async def test_a_change_that_keeps_them_asks_the_console_to_show_them(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        changed = await api.post(
            _url("/auth/password/change"),
            json={"current_password": _PASSWORD, "new_password": "a-replacement-password"},
            headers=await _signed_in(db, world.person),
        )

        assert changed.status_code == 200
        assert await _review_at(db, world.person) is not None
        replacement = {"Authorization": f"Bearer {changed.json()['access_token']}"}
        me = await api.get(_url("/auth/me"), headers=replacement)
        assert me.json()["credential_review_at"] is not None
        await _assert_integrations_remain(db, api, world)

    async def test_nothing_is_shown_when_nothing_acts_as_the_person(
        self, db: AsyncSession, api: AsyncClient
    ) -> None:
        person = await _person(db)

        changed = await api.post(
            _url("/auth/password/change"),
            json={"current_password": _PASSWORD, "new_password": "a-replacement-password"},
            headers=await _signed_in(db, person),
        )

        assert changed.status_code == 200
        assert await _review_at(db, person) is None

    async def test_a_change_that_revokes_ends_them_in_every_organization(
        self, db: AsyncSession, api: AsyncClient, world: World, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level("DEBUG")
        changed = await api.post(
            _url("/auth/password/change"),
            json={
                "current_password": _PASSWORD,
                "new_password": "a-replacement-password",
                "revoke_credentials": True,
            },
            headers=await _signed_in(db, world.person),
        )

        assert changed.status_code == 200
        left = await CredentialRevocationService(db).list_for(world.person.id)
        assert [item.kind for item in left.items] == ["routine_secret"]
        assert world.signed.event_secret_encrypted != "sealed-ciphertext"
        assert not await _works(api, world.acme_key)
        assert not await _works(api, world.globex_key)
        assert await _works(api, world.bystander_key)
        assert world.not_as_them.event_secret_encrypted == "sealed-ciphertext"
        assert await _review_at(db, world.person) is None
        entry = (
            await db.execute(
                select(AppAdminAuditLog).where(
                    AppAdminAuditLog.action == "user.credentials_revoked",
                    AppAdminAuditLog.organization_id.is_(None),
                )
            )
        ).scalar_one()
        assert entry.details is not None and entry.details["reason"] == "password_changed"
        assert _secrets_absent(changed.text, world)
        assert _secrets_absent(str(entry.details), world)
        assert _secrets_absent(caplog.text, world)

    async def test_a_reset_that_revokes_ends_them_with_the_sessions(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        world.person.email_verified_at = datetime.now(UTC)
        previous_session = await _signed_in(db, world.person)
        token = create_password_reset_token(
            subject=str(world.person.id), credential_version=world.person.credential_version
        )

        response = await api.post(
            _url("/auth/password-reset/confirm"),
            json={"token": token, "new_password": "a-reset-password", "revoke_credentials": True},
        )

        assert response.status_code == 200
        assert _secrets_absent(response.text, world)
        assert (await api.get(_url("/users/me"), headers=previous_session)).status_code == 401
        left = await CredentialRevocationService(db).list_for(world.person.id)
        assert [item.kind for item in left.items] == ["routine_secret"]
        assert world.signed.event_secret_encrypted != "sealed-ciphertext"
        assert await _works(api, world.bystander_key)
        assert await _review_at(db, world.person) is None
        reasons = (
            (
                await db.execute(
                    select(AppAdminAuditLog.details).where(
                        AppAdminAuditLog.action == "user.credentials_revoked"
                    )
                )
            )
            .scalars()
            .all()
        )
        assert reasons and all(d is not None and d["reason"] == "password_reset" for d in reasons)

    async def test_a_reset_that_keeps_them_asks_the_console_to_show_them(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        world.person.email_verified_at = datetime.now(UTC)
        token = create_password_reset_token(
            subject=str(world.person.id), credential_version=world.person.credential_version
        )

        response = await api.post(
            _url("/auth/password-reset/confirm"),
            json={"token": token, "new_password": "a-reset-password"},
        )

        assert response.status_code == 200
        assert await _review_at(db, world.person) is not None
        await _assert_integrations_remain(db, api, world)

    async def test_an_invalid_reset_link_revokes_nothing(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        token = create_password_reset_token(
            subject=str(world.person.id), credential_version=world.person.credential_version + 1
        )

        response = await api.post(
            _url("/auth/password-reset/confirm"),
            json={"token": token, "new_password": "a-reset-password", "revoke_credentials": True},
        )

        assert response.status_code == 401
        assert not await _password_changed(db, world.person, "a-reset-password")
        await _assert_integrations_remain(db, api, world)

    async def test_a_wrong_current_password_revokes_nothing(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        response = await api.post(
            _url("/auth/password/change"),
            json={
                "current_password": "not-the-password",
                "new_password": "a-replacement-password",
                "revoke_credentials": True,
            },
            headers=await _signed_in(db, world.person),
        )

        assert response.status_code == 401
        await _assert_integrations_remain(db, api, world)

    async def test_an_impersonation_cannot_revoke_through_a_password_change(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        with patch.object(auth_routes, "current_impersonation", return_value=object()):
            response = await api.post(
                _url("/auth/password/change"),
                json={
                    "current_password": _PASSWORD,
                    "new_password": "a-replacement-password",
                    "revoke_credentials": True,
                },
                headers=await _signed_in(db, world.person),
            )

        assert response.status_code == 403
        assert not await _password_changed(db, world.person, "a-replacement-password")
        await _assert_integrations_remain(db, api, world)

    async def test_a_non_boolean_choice_is_refused_on_its_field(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        response = await api.post(
            _url("/auth/password/change"),
            json={
                "current_password": _PASSWORD,
                "new_password": "a-replacement-password",
                "revoke_credentials": "perhaps",
            },
            headers=await _signed_in(db, world.person),
        )

        assert response.status_code == 422
        assert "revoke_credentials" in response.text
        assert not await _password_changed(db, world.person, "a-replacement-password")


class TestTheReviewAfterRecovery:
    async def test_dismissing_it_keeps_everything(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        world.person.credential_review_at = datetime.now(UTC)
        await db.flush()

        response = await api.post(
            _url("/users/me/credentials/review/dismiss"),
            headers=await _signed_in(db, world.person),
        )

        assert response.status_code == 204
        assert await _review_at(db, world.person) is None
        await _assert_integrations_remain(db, api, world)

    async def test_an_impersonation_cannot_dismiss_it_for_the_person(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        world.person.credential_review_at = datetime.now(UTC)
        await db.flush()

        with patch.object(users_routes, "current_impersonation", return_value=object()):
            response = await api.post(
                _url("/users/me/credentials/review/dismiss"),
                headers=await _signed_in(db, world.person),
            )

        assert response.status_code == 403
        assert await _review_at(db, world.person) is not None

    async def test_revoking_everything_closes_it(self, db: AsyncSession, world: World) -> None:
        world.person.credential_review_at = datetime.now(UTC)
        await db.flush()

        await CredentialRevocationService(db).revoke_all(
            world.person.id, reason="requested", actor_user_id=world.person.id
        )

        assert await _review_at(db, world.person) is None

    async def test_another_persons_review_is_not_theirs_to_dismiss(
        self, db: AsyncSession, api: AsyncClient, world: World
    ) -> None:
        world.bystander.credential_review_at = datetime.now(UTC)
        await db.flush()

        response = await api.post(
            _url("/users/me/credentials/review/dismiss"),
            headers=await _signed_in(db, world.person),
        )

        assert response.status_code == 204
        assert await _review_at(db, world.bystander) is not None
