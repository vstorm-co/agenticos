"""The capability catalog says which capabilities a call cannot use (#54)."""

import uuid
from collections.abc import Iterator

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import OrgRoleName
from app.main import app
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution

pytestmark = pytest.mark.anyio


@pytest.fixture
def member() -> Iterator[None]:
    app.dependency_overrides[deps.get_auth_context] = lambda: Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.MEMBER.value,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    yield
    app.dependency_overrides.clear()


@pytest.mark.usefixtures("member")
async def test_the_catalog_says_which_capabilities_a_call_hands_off(client: AsyncClient):
    resp = await client.get(f"{settings.API_V1_STR}/agents/capabilities")

    assert resp.status_code == 200
    by_id = {item["id"]: item for item in resp.json()["items"]}
    assert by_id["sandbox"]["voice"] == "hand_off"
    assert by_id["knowledge"]["voice"] == "live"
