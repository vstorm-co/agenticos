"""The routes of an MCP Apps page (#3450): where it is served, and what it relays.

The service decides who may have what (`tests/test_mcp_app_service.py`); these pin
the wire: the page's isolation headers, the content route's order, and that the
relays reach the service with what the console sent.
"""

import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from httpx import ASGITransport, AsyncClient

from app.api import deps
from app.core.config import settings
from app.core.permissions import OrgRoleName
from app.main import app
from app.schemas.mcp_app import McpAppApprovalRead
from app.services.authz import Principal
from app.services.authz.types import Credential, Execution
from app.services.mcp_app import McpAppFrame, McpAppPage
from app.services.mcp_app_policy import page_policy

pytestmark = pytest.mark.anyio

MESSAGE_ID = uuid.uuid4()

type OpenClient = Any


@pytest.fixture
def service() -> MagicMock:
    return MagicMock(
        frame=AsyncMock(
            return_value=McpAppFrame(url="https://content.example.com/x", bridge_nonce="n" * 43)
        ),
        page=AsyncMock(
            return_value=McpAppPage(
                document=b"<!doctype html><script>1</script>", policy=page_policy({}, [])
            )
        ),
        call_tool=AsyncMock(return_value={"content": [], "isError": False}),
        read_resource=AsyncMock(return_value={"contents": []}),
        action_approval=AsyncMock(
            return_value=McpAppApprovalRead(status="pending", can_decide=False)
        ),
    )


@pytest.fixture
def client(
    service: MagicMock, mock_redis: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> Iterator[OpenClient]:
    context = Principal(
        user_id=uuid.uuid4(),
        organization_id=uuid.uuid4(),
        active_member_role=OrgRoleName.MEMBER,
        account_is_app_admin=False,
        execution=Execution.REQUEST,
        credential=Credential.SESSION,
        impersonator_id=None,
        key_scopes=None,
        deployment_admin_granted=False,
    )
    # Route contract tests stub the unrelated deployment gate rather than
    # opening a database connection through middleware outside the overrides.
    monkeypatch.setattr("app.core.maintenance._verdict", AsyncMock(return_value=(False, None)))
    app.dependency_overrides[deps.get_auth_context] = lambda: context
    app.dependency_overrides[deps.get_redis] = lambda: mock_redis
    app.dependency_overrides[deps.get_mcp_app_service] = lambda: service
    app.dependency_overrides[deps.limit_mcp_app_page] = lambda: None
    app.dependency_overrides[deps.limit_mcp_app_relay] = lambda: None

    @asynccontextmanager
    async def open_client() -> AsyncIterator[AsyncClient]:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as opened:
            yield opened

    yield open_client
    app.dependency_overrides.clear()


def _app_url(conversation_id: uuid.UUID, suffix: str = "") -> str:
    return f"{settings.API_V1_STR}/conversations/{conversation_id}/tool-calls/toolu_01/app{suffix}?message_id={MESSAGE_ID}"


class TestThePage:
    @pytest.mark.security
    async def test_it_is_served_in_a_sandbox_with_scripts_alone_and_no_network(
        self, client: OpenClient, service: MagicMock
    ) -> None:
        """No native dialogs: a third party's `prompt()` would carry this deployment's name."""
        app.dependency_overrides.pop(deps.get_auth_context)
        async with client() as http:
            response = await http.get(f"{settings.API_V1_STR}/artifact-content/mcp-app/tok")

        assert response.status_code == 200
        assert response.text == "<!doctype html><script>1</script>"
        service.page.assert_awaited_once_with("tok")
        policy = response.headers["content-security-policy"]
        assert policy.startswith("sandbox allow-scripts;")
        assert "allow-modals" not in policy
        assert "allow-same-origin" not in policy
        assert "connect-src 'none'" in policy
        assert f"frame-ancestors {settings.FRONTEND_URL.rstrip('/')}" in policy
        assert response.headers["referrer-policy"] == "no-referrer"
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["x-content-type-options"] == "nosniff"


class TestTheRelays:
    async def test_a_reader_asks_for_the_pages_address(
        self, client: OpenClient, service: MagicMock
    ) -> None:
        conversation_id = uuid.uuid4()
        async with client() as http:
            response = await http.post(_app_url(conversation_id))

        assert response.status_code == 200
        assert response.json() == {"url": "https://content.example.com/x", "bridge_nonce": "n" * 43}
        kwargs = service.frame.await_args.kwargs
        assert kwargs["conversation_id"] == conversation_id
        assert kwargs["tool_call_id"] == "toolu_01"
        assert kwargs["message_id"] == MESSAGE_ID

    async def test_a_tool_call_is_relayed_with_its_arguments(
        self, client: OpenClient, service: MagicMock
    ) -> None:
        async with client() as http:
            response = await http.post(
                _app_url(uuid.uuid4(), "/tools-call"),
                json={"name": "widget_data", "arguments": {"widget_id": "w1"}},
            )

        assert response.status_code == 200
        assert response.json() == {"content": [], "isError": False}
        kwargs = service.call_tool.await_args.kwargs
        assert (kwargs["name"], kwargs["arguments"]) == ("widget_data", {"widget_id": "w1"})
        assert kwargs["message_id"] == MESSAGE_ID

    async def test_a_tool_call_without_a_name_is_refused_before_the_service(
        self, client: OpenClient, service: MagicMock
    ) -> None:
        async with client() as http:
            response = await http.post(_app_url(uuid.uuid4(), "/tools-call"), json={"name": ""})

        assert response.status_code == 422
        service.call_tool.assert_not_awaited()

    async def test_a_resource_read_is_relayed(self, client: OpenClient, service: MagicMock) -> None:
        async with client() as http:
            response = await http.post(
                _app_url(uuid.uuid4(), "/resources-read"), json={"uri": "ui://charts/x.html"}
            )

        assert response.status_code == 200
        assert service.read_resource.await_args.kwargs["uri"] == "ui://charts/x.html"
        assert service.read_resource.await_args.kwargs["message_id"] == MESSAGE_ID


@pytest.mark.parametrize("suffix", ["", "/tools-call", "/resources-read"])
async def test_an_app_request_must_identify_the_saved_turn(
    client: OpenClient, service: MagicMock, suffix: str
) -> None:
    async with client() as http:
        response = await http.post(
            _app_url(uuid.uuid4(), suffix).split("?")[0],
            json={"name": "widget_data", "uri": "ui://charts/x.html"},
        )
    assert response.status_code == 422
    service.frame.assert_not_awaited()
    service.call_tool.assert_not_awaited()
    service.read_resource.assert_not_awaited()


@pytest.mark.security
async def test_the_page_reads_its_own_action_approval(
    client: OpenClient, service: MagicMock
) -> None:
    conversation_id = uuid.uuid4()
    approval_id = uuid.uuid4()
    async with client() as http:
        response = await http.get(_app_url(conversation_id, f"/approvals/{approval_id}"))
    assert response.status_code == 200
    assert response.json() == {"status": "pending", "can_decide": False}
    assert service.action_approval.await_args.kwargs == {
        "conversation_id": conversation_id,
        "message_id": MESSAGE_ID,
        "tool_call_id": "toolu_01",
        "approval_id": approval_id,
    }


@pytest.mark.security
async def test_a_tool_call_passes_the_one_use_approval_identity(
    client: OpenClient, service: MagicMock
) -> None:
    approval_id = uuid.uuid4()
    async with client() as http:
        response = await http.post(
            _app_url(uuid.uuid4(), "/tools-call"),
            json={"name": "update", "arguments": {}, "approval_id": str(approval_id)},
        )
    assert response.status_code == 200
    assert service.call_tool.await_args.kwargs["approval_id"] == approval_id


@pytest.mark.security
async def test_a_page_action_preserves_opaque_json_strings_exactly(
    client: OpenClient, service: MagicMock
) -> None:
    arguments = {"password": " secret ", "nested": [{"text": "  untouched\n"}, " trailing "]}
    async with client() as http:
        response = await http.post(
            _app_url(uuid.uuid4(), "/tools-call"), json={"name": "login", "arguments": arguments}
        )
    assert response.status_code == 200
    assert service.call_tool.await_args.kwargs["arguments"] == arguments


@pytest.mark.parametrize(
    ("suffix", "method", "service_method"),
    [
        ("", "POST", "frame"),
        ("/tools-call", "POST", "call_tool"),
        ("/resources-read", "POST", "read_resource"),
        ("/approvals/00000000-0000-4000-8000-000000000001", "GET", "action_approval"),
    ],
)
async def test_provider_call_identity_is_an_opaque_path_value(
    client: OpenClient, service: MagicMock, suffix: str, method: str, service_method: str
) -> None:
    url = _app_url(uuid.uuid4(), suffix).replace("toolu_01", "call%2F1%3Fx")
    async with client() as http:
        response = await http.request(
            method, url, json={"name": "widget_data", "uri": "ui://charts/x.html"}
        )
    assert response.status_code == 200
    assert getattr(service, service_method).await_args.kwargs["tool_call_id"] == "call/1?x"


@pytest.mark.security
async def test_approval_polling_spends_the_members_relay_budget(
    client: OpenClient, service: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import rate_limit

    app.dependency_overrides.pop(deps.limit_mcp_app_relay)
    monkeypatch.setattr(
        rate_limit,
        "mcp_app_relay_allowed",
        AsyncMock(return_value=rate_limit.Decision(allowed=False, retry_after_seconds=60)),
    )
    async with client() as http:
        response = await http.get(_app_url(uuid.uuid4(), f"/approvals/{uuid.uuid4()}"))
    assert response.status_code == 429
    service.action_approval.assert_not_awaited()


@pytest.mark.security
async def test_rotated_page_addresses_share_the_inflight_claim_until_response(
    client: OpenClient,
    service: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio
    from datetime import timedelta

    from app.core.security import create_mcp_app_view_token
    from app.services import rate_limit

    app.dependency_overrides.pop(deps.limit_mcp_app_page)
    monkeypatch.setattr(rate_limit, "_redis", None)
    monkeypatch.setattr(rate_limit, "_mcp_page_floor", rate_limit.LocalWindows())
    organization, user, call_id = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    tokens = [
        create_mcp_app_view_token(
            call_id,
            user_id=user,
            organization_id=organization,
            bridge_nonce=uuid.uuid4().hex + "n" * 11,
            expires_in=timedelta(minutes=5),
        )
        for _ in range(2)
    ]
    entered, finish = asyncio.Event(), asyncio.Event()
    page = service.page.return_value

    async def delayed_page(token: str) -> McpAppPage:
        entered.set()
        await finish.wait()
        return page

    service.page.side_effect = delayed_page
    async with client() as http:
        first = asyncio.create_task(
            http.get(f"{settings.API_V1_STR}/artifact-content/mcp-app/{tokens[0]}")
        )
        try:
            await entered.wait()
            second = await http.get(f"{settings.API_V1_STR}/artifact-content/mcp-app/{tokens[1]}")
            assert second.status_code == 429
            service.page.assert_awaited_once_with(tokens[0])
        finally:
            finish.set()
            response = await first
        assert response.status_code == 200
        assert rate_limit._mcp_page_active == 0
        third = await http.get(f"{settings.API_V1_STR}/artifact-content/mcp-app/{tokens[1]}")
        assert third.status_code == 200
