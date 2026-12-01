"""Deployment and organization policy are evaluated against each active session."""

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.api.deps import get_db_session
from app.core.config import settings
from app.core.exceptions import MfaPolicyError
from app.core.security import create_access_token, create_refresh_token
from app.db.models.organization import Organization, OrganizationMember, OrgRole
from app.db.models.user import User
from app.main import app
from app.schemas.mfa import MfaMethod
from app.services.session import SessionService
from app.services.ws_auth import authenticate_socket_token

pytestmark = [pytest.mark.anyio, pytest.mark.security]


async def _session(db: AsyncSession, user: User, method: MfaMethod | None = None) -> str:
    session = await SessionService(db).create_session(
        user_id=user.id,
        refresh_token=create_refresh_token(
            str(user.id), credential_version=user.credential_version
        ),
        mfa_method=method,
        signed_in=True,
    )
    return create_access_token(str(user.id), sid=str(session.id))


async def test_live_mfa_policy_denies_an_existing_unverified_session_only_in_its_scope(
    engine: AsyncEngine, client: AsyncClient
) -> None:
    sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def request_db() -> AsyncIterator[AsyncSession]:
        async with sessions.begin() as db:
            yield db

    app.dependency_overrides[get_db_session] = request_db

    async with sessions.begin() as db:
        user = User(
            email="admin@example.com",
            hashed_password="test-hash",
            is_active=True,
            is_app_admin=True,
            oidc_mfa_verified_at=datetime.now(UTC),
        )
        member = User(email="member@example.com", hashed_password="test-hash", is_active=True)
        db.add_all([user, member])
        await db.flush()
        required = Organization(
            name="Restricted", slug="restricted", created_by_user_id=user.id, require_mfa=True
        )
        optional = Organization(name="Open", slug="open", created_by_user_id=user.id)
        db.add_all([required, optional])
        await db.flush()
        db.add_all(
            [
                OrganizationMember(organization_id=org.id, user_id=user.id, role=OrgRole.OWNER)
                for org in (required, optional)
            ]
        )
        db.add(
            OrganizationMember(organization_id=required.id, user_id=member.id, role=OrgRole.MEMBER)
        )
        member_session = await _session(db, member, "totp")
        unverified_session_token = await _session(db, user)
        totp = await _session(db, user, "totp")
        oidc = await _session(db, user, "oidc")
        public_id = uuid4()

    def headers(token: str, org_id: UUID | None = None) -> dict[str, str]:
        result = {"Authorization": f"Bearer {token}"}
        if org_id is not None:
            result["X-Organization-Id"] = str(org_id)
        return result

    base = settings.API_V1_STR
    allowed = await client.get(
        f"{base}/orgs/{optional.id}", headers=headers(unverified_session_token)
    )
    assert allowed.status_code == 200, allowed.text
    assert (
        await client.get(f"{base}/orgs", headers=headers(unverified_session_token))
    ).status_code == 200

    for path, org_header in [(f"/orgs/{required.id}", None), ("/me/permissions", required.id)]:
        response = await client.get(
            f"{base}{path}", headers=headers(unverified_session_token, org_header)
        )
        assert response.status_code == 403, response.text
        assert response.json()["error"]["code"] == "MFA_REQUIRED"
        assert response.json()["error"]["details"] == {
            "scope": "organization",
            "org_id": str(required.id),
        }
        for proof in (totp, oidc):
            assert (
                await client.get(f"{base}{path}", headers=headers(proof, org_header))
            ).status_code == 200

    assert (
        await client.get(f"{base}/orgs/{public_id}", headers=headers(unverified_session_token))
    ).status_code == 404
    members_path = f"{base}/orgs/{required.id}/members"
    for proof, visible in ((totp, True), (member_session, False)):
        roster = await client.get(members_path, headers=headers(proof))
        assert roster.status_code == 200, roster.text
        admin_row = next(row for row in roster.json()["items"] if row["user_id"] == str(user.id))
        assert (admin_row["oidc_mfa_verified_at"] is not None) is visible
        assert admin_row["totp_enabled"] is (False if visible else None)
    for settings_path in (f"{base}/orgs/{required.id}", f"{base}/admin/settings"):
        denied_editor = await client.patch(
            settings_path, headers=headers(member_session), json={"require_mfa": False}
        )
        assert denied_editor.status_code == 403

    refused_change = await client.patch(
        f"{base}/orgs/{optional.id}",
        headers=headers(unverified_session_token),
        json={"require_mfa": True},
    )
    assert refused_change.status_code == 403
    delete = await client.delete(
        f"{base}/orgs/{required.id}", headers=headers(unverified_session_token)
    )
    assert delete.status_code == 403 and delete.json()["error"]["code"] == "MFA_REQUIRED"
    avatar = await client.post(
        f"{base}/orgs/{required.id}/avatar",
        headers=headers(unverified_session_token),
        files={"file": ("avatar.png", b"image bytes", "image/png")},
    )
    assert avatar.status_code == 403 and avatar.json()["error"]["code"] == "MFA_REQUIRED"

    changed = await client.patch(
        f"{base}/orgs/{optional.id}", headers=headers(totp), json={"require_mfa": True}
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["require_mfa"] is True

    async with sessions.begin() as db:
        with pytest.raises(MfaPolicyError):
            await authenticate_socket_token(
                db, unverified_session_token, organization_id=required.id
            )
        assert (
            await authenticate_socket_token(db, totp, organization_id=required.id)
        ).id == user.id

    unverified_update = await client.patch(
        f"{base}/admin/settings",
        headers=headers(unverified_session_token),
        json={"require_mfa": True},
    )
    assert unverified_update.status_code == 403
    verified_update = await client.patch(
        f"{base}/admin/settings", headers=headers(oidc), json={"require_mfa": True}
    )
    assert verified_update.status_code == 200, verified_update.text
    assert verified_update.json()["require_mfa"] is True

    response = await client.get(f"{base}/orgs", headers=headers(unverified_session_token))
    assert response.status_code == 403 and response.json()["error"]["details"] == {
        "scope": "deployment"
    }
    me = await client.get(f"{base}/auth/me", headers=headers(unverified_session_token))
    assert me.status_code == 200 and me.json()["mfa_required"] and not me.json()["mfa_verified"]
    status = await client.get(f"{base}/auth/mfa", headers=headers(unverified_session_token))
    assert status.status_code == 200 and status.json()["available"]
    assert (await client.get(f"{base}/orgs", headers=headers(oidc))).status_code == 200
    async with sessions() as db:
        with pytest.raises(MfaPolicyError):
            await authenticate_socket_token(db, unverified_session_token)
