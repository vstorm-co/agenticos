"""`GET /providers/realtime-models`: the Voice card's picker, over the wire (#54)."""

import uuid
from collections.abc import Iterator

import pytest
from httpx import AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import OrgRoleName
from app.main import app
from app.services.authz.types import Credential, Execution, Principal

pytestmark = pytest.mark.anyio

_V1 = settings.API_V1_STR


@pytest.fixture
def member() -> Iterator[None]:
    """A signed-in member, who holds `agents:view`."""
    app.dependency_overrides[deps.get_auth_context] = lambda: Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.MEMBER.value,
        account_is_app_admin=False,
        credential=Credential.SESSION,
        execution=Execution.REQUEST,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    yield
    app.dependency_overrides.clear()


@pytest.mark.usefixtures("member")
async def test_the_catalog_lists_providers_and_their_voices(client: AsyncClient):
    resp = await client.get(f"{_V1}/providers/realtime-models")

    assert resp.status_code == 200
    body = resp.json()
    openai = next(item for item in body["items"] if item["provider"] == "openai")
    assert openai["models"][0]["transport"] == "webrtc"
    assert "marin" in openai["models"][0]["voices"]
    elevenlabs = next(item for item in body["items"] if item["provider"] == "elevenlabs")
    assert elevenlabs["models"][0]["unreported_token_usage"] is True
    assert elevenlabs["models"][0]["transport"] == "relay"
    assert elevenlabs["models"][0]["default_language"] == "en"
    assert body["total"] == len(body["items"])
