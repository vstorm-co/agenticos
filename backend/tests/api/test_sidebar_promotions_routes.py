"""Invitation reads work before organization creation and never accept delegated keys."""

from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from fastapi import Request
from httpx import AsyncClient

from app.api import deps
from app.db.models.organization import Organization
from app.db.models.user import User
from app.main import app
from app.schemas.console_experience import SidebarPromotionsRead
from app.services.api_key import KeyCaller
from app.services.authz.types import Credential, Execution, Principal

pytestmark = pytest.mark.anyio


async def test_personal_routes_forward_optional_org_and_client_without_request_identities(
    client: AsyncClient,
) -> None:
    actor = User(id=uuid4(), is_active=True, is_app_admin=True)
    state = SidebarPromotionsRead(
        user_id=actor.id, organization_id=None, server_time=datetime.now(UTC), items=[]
    )
    service = AsyncMock()
    service.sidebar_promotions.return_value = service.dismiss_sidebar_desktop.return_value = state
    app.dependency_overrides[deps.get_current_user] = lambda: actor
    app.dependency_overrides[deps.get_console_experience_service] = lambda: service
    assert (
        await client.get("/api/v1/users/me/sidebar-promotions?client=native")
    ).status_code == 200
    service.sidebar_promotions.assert_awaited_once_with(actor, None, "native")
    org = uuid4()
    response = await client.post(
        "/api/v1/users/me/sidebar-promotions/desktop-dismissal?client=desktop-browser",
        headers={"X-Organization-Id": str(org)},
        json={"user_id": str(uuid4()), "until": "2099-01-01"},
    )
    assert response.status_code == 200
    service.dismiss_sidebar_desktop.assert_awaited_once_with(actor, org, "desktop-browser")
    for path in (
        "/api/v1/users/me/sidebar-promotions?client=unknown",
        "/api/v1/users/me/sidebar-promotions?client=desktop",
    ):
        assert (await client.get(path)).status_code == 422
    assert (
        await client.get(
            "/api/v1/users/me/sidebar-promotions", headers={"X-Organization-Id": "invalid"}
        )
    ).status_code == 422


@pytest.mark.security
@pytest.mark.parametrize("surface", ["mcp", "api_key"])
async def test_promotions_refuse_delegated_keys_even_for_no_org_app_admin(
    client: AsyncClient, surface
) -> None:
    actor = User(id=uuid4(), is_active=True, is_app_admin=True)
    org = Organization(id=uuid4(), name="Demo")
    caller = KeyCaller(
        user=actor,
        organization=org,
        context=Principal(
            user_id=actor.id,
            organization_id=org.id,
            active_member_role="owner",
            account_is_app_admin=True,
            credential=Credential.SESSION,
            execution=Execution.REQUEST,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
        ),
        api_key_id=uuid4(),
        prefix="test",
        surface=surface,
        deployment_admin_granted=True,
    )

    async def keyed_user(request: Request):
        request.state.api_key_caller = caller
        return actor

    service = AsyncMock()
    app.dependency_overrides[deps.get_current_user] = keyed_user
    app.dependency_overrides[deps.get_console_experience_service] = lambda: service
    assert (await client.get("/api/v1/users/me/sidebar-promotions")).status_code == 403
    assert (
        await client.post("/api/v1/users/me/sidebar-promotions/desktop-dismissal")
    ).status_code == 403
    service.sidebar_promotions.assert_not_awaited()
    service.dismiss_sidebar_desktop.assert_not_awaited()


@pytest.mark.security
async def test_promotions_refuse_impersonated_account_even_for_admin(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.core.audit import current_impersonator, set_impersonator
    from app.services import console_experience

    actor = User(id=uuid4(), is_active=True, is_app_admin=True)
    service = console_experience.ConsoleExperienceService(AsyncMock())
    saved = AsyncMock()
    monkeypatch.setattr(console_experience.user_repo, "set_desktop_install_snooze", saved)
    app.dependency_overrides[deps.get_current_user] = lambda: actor
    app.dependency_overrides[deps.get_console_experience_service] = lambda: service
    previous = current_impersonator()
    try:
        set_impersonator(uuid4())
        assert (await client.get("/api/v1/users/me/sidebar-promotions")).status_code == 403
        assert (
            await client.post("/api/v1/users/me/sidebar-promotions/desktop-dismissal")
        ).status_code == 403
        saved.assert_not_awaited()
    finally:
        set_impersonator(previous)
