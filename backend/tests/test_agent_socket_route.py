"""The console's chat socket refuses an organization API key (Codex review of #2062)."""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import WebSocketDisconnect

from app.api.routes.v1 import agent
from app.api.routes.v1.agent import agent_websocket
from app.services import rate_limit
from app.services.api_key import KeyCaller
from app.services.authz.types import Credential, Execution, Principal

pytestmark = pytest.mark.anyio


@pytest.mark.security
async def test_a_key_is_refused_before_the_socket_is_accepted() -> None:
    """A run on this socket is a person at the keyboard - their personal
    connections and no per-key limit - which a key is not."""
    organization_id = uuid.uuid4()
    websocket = MagicMock()
    websocket.close = AsyncMock()
    websocket.accept = AsyncMock()
    websocket.state.api_key_caller = KeyCaller(
        user=MagicMock(),
        organization=MagicMock(id=organization_id),
        context=Principal(
            user_id=uuid.uuid4(),
            organization_id=organization_id,
            active_member_role="owner",
            credential=Credential.SESSION,
            execution=Execution.REQUEST,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            account_is_app_admin=False,
        ),
        api_key_id=uuid.uuid4(),
        prefix="aos_0123abcd",
    )
    await agent_websocket(websocket, MagicMock(), MagicMock())
    websocket.close.assert_awaited_once_with(
        code=4003, reason="API keys are not accepted on the chat socket"
    )
    websocket.accept.assert_not_awaited()


@pytest.mark.security
@pytest.mark.parametrize("by_organization", [False, True])
async def test_chat_socket_slots_are_bounded_and_released_after_disconnect(
    monkeypatch: pytest.MonkeyPatch, by_organization: bool
) -> None:
    monkeypatch.setattr(rate_limit, "_redis", None)
    monkeypatch.setattr(agent, "_SOCKETS_PER_PRINCIPAL", 1)
    monkeypatch.setattr(agent, "_SOCKETS_PER_ORGANIZATION", 1 if by_organization else 3)
    org = MagicMock(id=uuid.uuid4())
    user = MagicMock(id=uuid.uuid4())
    other = MagicMock(id=uuid.uuid4()) if by_organization else user

    def socket() -> MagicMock:
        ws = MagicMock()
        ws.accept = AsyncMock()
        ws.close = AsyncMock()
        ws.receive_json = AsyncMock(side_effect=WebSocketDisconnect)
        return ws

    first, refused, replacement = socket(), socket(), socket()

    async def receive() -> None:
        await agent_websocket(refused, other, org)
        raise WebSocketDisconnect

    first.receive_json = AsyncMock(side_effect=receive)
    replacement.receive_json = AsyncMock(side_effect=[{"type": "typing"}, WebSocketDisconnect()])
    with patch.object(agent, "AgentSession") as sessions:
        sessions.return_value.shutdown = AsyncMock()
        sessions.return_value.handle_frame = AsyncMock()
        await agent_websocket(first, user, org)
        refused.close.assert_awaited_once_with(code=1008, reason="Too many chat connections")
        refused.receive_json.assert_not_awaited()
        assert sessions.call_count == 1
        await agent_websocket(replacement, other, org)
        replacement.close.assert_not_awaited()
        assert replacement.receive_json.await_count == 2
        sessions.return_value.handle_frame.assert_awaited_once_with({"type": "typing"})
        assert sessions.return_value.shutdown.await_count == 2
    assert not agent.manager.active_connections
