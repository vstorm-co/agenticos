"""The actions that hand an organization, or lasting access to it, to someone else.

Transferring ownership, deleting the organization, inviting people, issuing an API
key and connecting an application each outlive the session that does them, so each
needs a recent sign-in or the password typed again - and the organization changes
each records are on its audit trail. Through the real routes, against real rows.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api import deps
from app.core.config import settings
from app.core.permissions import Perm
from app.core.security import create_access_token, get_password_hash
from app.db.models.audit_log import AppAdminAuditLog
from app.db.models.organization import Organization, OrganizationMember
from app.db.models.user import User
from app.main import app
from app.repositories import member_repo, organization_repo, session_repo
from app.schemas.api_key import ApiKeyCreate
from app.services.api_key import ApiKeyService
from app.services.authz.types import Credential, Execution, Principal
from app.services.invitation import InvitationService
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


async def _organization(db: AsyncSession, owner: User) -> Organization:
    organization = Organization(
        name="Acme", slug=f"acme-{uuid.uuid4().hex[:8]}", created_by_user_id=owner.id
    )
    db.add(organization)
    await db.flush()
    db.add(OrganizationMember(organization_id=organization.id, user_id=owner.id, role="owner"))
    await db.flush()
    return organization


async def _signed_in(
    db: AsyncSession, user: User, organization: Organization, *, proved: timedelta | None
) -> dict[str, str]:
    row = await session_repo.create(
        db,
        user_id=user.id,
        refresh_token_hash=hash_token(uuid.uuid4().hex),
        expires_at=datetime.now(UTC) + timedelta(days=1),
        authenticated_at=None if proved is None else datetime.now(UTC) - proved,
    )
    token = create_access_token(str(user.id), sid=str(row.id))
    return {"Authorization": f"Bearer {token}", "X-Organization-Id": str(organization.id)}


async def _actions(db: AsyncSession, organization: Organization) -> list[str]:
    rows = await db.execute(
        select(AppAdminAuditLog.action)
        .where(AppAdminAuditLog.organization_id == organization.id)
        .order_by(AppAdminAuditLog.seq)
    )
    return list(rows.scalars())


class _Org:
    def __init__(self, owner: User, organization: Organization, admin: User) -> None:
        self.owner = owner
        self.organization = organization
        self.admin = admin


@pytest.fixture
async def org(db: AsyncSession) -> _Org:
    owner = await _person(db)
    organization = await _organization(db, owner)
    admin = await _person(db)
    db.add(OrganizationMember(organization_id=organization.id, user_id=admin.id, role="admin"))
    await db.flush()
    return _Org(owner, organization, admin)


def _sensitive(org: _Org) -> list[tuple[str, str, dict[str, object] | None]]:
    o = org.organization.id
    return [
        ("post", f"/orgs/{o}/transfer-ownership", {"new_owner_user_id": str(org.admin.id)}),
        ("delete", f"/orgs/{o}", None),
        ("post", f"/orgs/{o}/invitations", {"email": "new@example.com", "role": "member"}),
        ("post", f"/orgs/{o}/invitations/link", {"role": "member"}),
        ("post", "/api-keys", {"name": "ci", "scopes": ["agents:view"]}),
        ("post", f"/mcp-oauth/requests/{uuid.uuid4()}/approve", {"scopes": ["agents:view"]}),
    ]


class TestARecentSignInIsNeeded:
    async def test_a_session_signed_in_long_ago_is_asked_first_for_each(
        self, db: AsyncSession, api: AsyncClient, org: _Org
    ) -> None:
        headers = await _signed_in(db, org.owner, org.organization, proved=timedelta(hours=2))

        codes = [
            (await api.request(method, _url(path), json=body, headers=headers)).json()["error"][
                "code"
            ]
            for method, path, body in _sensitive(org)
        ]

        assert codes == ["STEP_UP_REQUIRED"] * 6
        assert (
            await member_repo.get(db, organization_id=org.organization.id, user_id=org.owner.id)
            is not None
        )
        assert await organization_repo.get_by_id(db, org.organization.id) is not None
        assert await _actions(db, org.organization) == []

    async def test_an_api_key_cannot_hand_the_organization_over_or_delete_it(
        self, db: AsyncSession, api: AsyncClient, org: _Org
    ) -> None:
        ctx = Principal(
            user_id=org.owner.id,
            organization_id=org.organization.id,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        key = (
            await ApiKeyService(db).create(
                ctx,
                ApiKeyCreate(name="ops", scopes=[Perm.MEMBERS_MANAGE, Perm.ROLES_MANAGE]),
            )
        ).key
        headers = {"Authorization": f"Bearer {key}"}
        o = org.organization.id

        transfer = await api.post(
            _url(f"/orgs/{o}/transfer-ownership"),
            json={"new_owner_user_id": str(org.admin.id)},
            headers=headers,
        )
        deleted = await api.delete(_url(f"/orgs/{o}"), headers=headers)
        invited = await api.post(
            _url(f"/orgs/{o}/invitations"),
            json={"email": "scripted@example.com", "role": "member"},
            headers=headers,
        )

        assert transfer.status_code == 403
        assert deleted.status_code == 403
        assert {transfer.json()["error"]["code"], deleted.json()["error"]["code"]} == {
            "AUTHORIZATION_ERROR"
        }
        assert invited.status_code == 201


class TestAKeyMintedForARun:
    async def test_cannot_invite_whatever_it_holds(
        self, db: AsyncSession, api: AsyncClient, org: _Org
    ) -> None:
        """A run's key carries the session that started the run, which may not have
        confirmed anything - unlike a key a person issued."""
        ctx = Principal(
            user_id=org.owner.id,
            organization_id=org.organization.id,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        )
        key = await ApiKeyService(db).issue_for_run(ctx)
        assert key is not None
        headers = {"Authorization": f"Bearer {key}"}
        o = org.organization.id

        emailed = await api.post(
            _url(f"/orgs/{o}/invitations"),
            json={"email": "newcomer@example.com", "role": "admin"},
            headers=headers,
        )
        link = await api.post(
            _url(f"/orgs/{o}/invitations/link"), json={"role": "admin"}, headers=headers
        )

        assert (emailed.status_code, link.status_code) == (403, 403)
        assert await _actions(db, org.organization) == []


class TestADisabledAccount:
    async def test_cannot_be_handed_the_organization(
        self, db: AsyncSession, api: AsyncClient, org: _Org
    ) -> None:
        """The member list shows disabled accounts too; an owner who cannot sign in
        would leave nobody able to administer the organization or hand it back."""
        headers = await _signed_in(db, org.owner, org.organization, proved=timedelta(minutes=1))
        org.admin.is_active = False
        await db.flush()

        response = await api.post(
            _url(f"/orgs/{org.organization.id}/transfer-ownership"),
            json={"new_owner_user_id": str(org.admin.id)},
            headers=headers,
        )

        assert response.status_code == 400
        assert response.json()["error"]["message"] == "A disabled account cannot become the owner"
        owner = await member_repo.get(db, organization_id=org.organization.id, user_id=org.owner.id)
        admin = await member_repo.get(db, organization_id=org.organization.id, user_id=org.admin.id)
        assert owner is not None and owner.role == "owner"
        assert admin is not None and admin.role == "admin"
        assert await _actions(db, org.organization) == []


class TestWhatTheTrailRecords:
    async def test_handing_over_ownership_is_recorded_with_both_people(
        self, db: AsyncSession, api: AsyncClient, org: _Org
    ) -> None:
        headers = await _signed_in(db, org.owner, org.organization, proved=timedelta(minutes=1))

        response = await api.post(
            _url(f"/orgs/{org.organization.id}/transfer-ownership"),
            json={"new_owner_user_id": str(org.admin.id)},
            headers=headers,
        )

        assert response.status_code == 204
        [entry] = (
            await db.execute(
                select(AppAdminAuditLog).where(
                    AppAdminAuditLog.action == "organization.ownership_transferred"
                )
            )
        ).scalars()
        assert entry.organization_id == org.organization.id
        assert entry.actor_user_id == org.owner.id
        assert entry.details == {
            "from_user_id": str(org.owner.id),
            "to_user_id": str(org.admin.id),
        }

    async def test_deleting_the_organization_stays_on_record(
        self, db: AsyncSession, api: AsyncClient, org: _Org
    ) -> None:
        headers = await _signed_in(db, org.owner, org.organization, proved=timedelta(minutes=1))

        response = await api.delete(_url(f"/orgs/{org.organization.id}"), headers=headers)

        assert response.status_code == 204
        assert await organization_repo.get_by_id(db, org.organization.id) is None
        [entry] = (
            await db.execute(
                select(AppAdminAuditLog).where(AppAdminAuditLog.action == "organization.deleted")
            )
        ).scalars()
        assert entry.organization_id == org.organization.id
        assert entry.details == {"name": "Acme", "slug": org.organization.slug}

    async def test_an_invitation_is_recorded_from_creation_to_acceptance(
        self, db: AsyncSession, api: AsyncClient, org: _Org
    ) -> None:
        headers = await _signed_in(db, org.owner, org.organization, proved=timedelta(minutes=1))
        o = org.organization.id
        newcomer = await _person(db)

        emailed = await api.post(
            _url(f"/orgs/{o}/invitations"),
            json={"email": newcomer.email, "role": "member"},
            headers=headers,
        )
        link = await api.post(_url(f"/orgs/{o}/invitations/link"), json={}, headers=headers)
        revoked = await api.delete(
            _url(f"/orgs/{o}/invitations/{link.json()['id']}"), headers=headers
        )
        await InvitationService(db).accept(
            emailed.json()["invitation_token"], accepting_user_id=newcomer.id
        )

        assert (emailed.status_code, link.status_code, revoked.status_code) == (201, 201, 204)
        assert await _actions(db, org.organization) == [
            "invitation.created",
            "invitation.link_created",
            "invitation.revoked",
            "invitation.accepted",
            "member.added",
        ]

    async def test_an_invitee_turning_down_their_invitation_is_recorded_too(
        self, db: AsyncSession, org: _Org
    ) -> None:
        newcomer = await _person(db)
        invite, _ = await InvitationService(db).invite(
            org.organization.id,
            newcomer.email,
            "member",
            Principal(
                user_id=org.owner.id,
                organization_id=org.organization.id,
                active_member_role="owner",
                account_is_app_admin=False,
                execution=Execution.REQUEST,
                credential=Credential.SESSION,
                impersonator_id=None,
                key_scopes=None,
                deployment_admin_granted=False,
            ),
        )

        await InvitationService(db).revoke(invite.token, newcomer.id)

        assert (await _actions(db, org.organization))[-1] == "invitation.revoked"

    async def test_a_session_that_confirmed_it_is_them_may_issue_a_key(
        self, db: AsyncSession, api: AsyncClient, org: _Org
    ) -> None:
        headers = await _signed_in(db, org.owner, org.organization, proved=None)

        confirmed = await api.post(
            _url("/auth/step-up"), json={"password": _PASSWORD}, headers=headers
        )
        issued = await api.post(
            _url("/api-keys"), json={"name": "ci", "scopes": ["agents:view"]}, headers=headers
        )

        assert confirmed.status_code == 204
        assert issued.status_code == 201
