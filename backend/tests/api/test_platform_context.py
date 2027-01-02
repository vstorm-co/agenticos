"""Connection discovery distinguishes a console session from a narrowed token."""

from uuid import uuid4

import pytest
from httpx import AsyncClient

from app.api import deps
from app.main import app
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

pytestmark = pytest.mark.anyio


async def test_console_context_reports_no_granted_token_scopes(client: AsyncClient) -> None:
    ctx = Principal(
        user_id=uuid4(),
        organization_id=uuid4(),
        active_member_role="owner",
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    app.dependency_overrides[deps.get_auth_context] = lambda: ctx
    response = await client.get("/api/v1/me/platform-context")
    assert response.status_code == 200
    body = response.json()
    assert body["authentication"] == "session" and body["granted_scopes"] is None
    assert body["organization_id"] == str(ctx.organization_id)
    assert "solution_bundles" in body["features"]
