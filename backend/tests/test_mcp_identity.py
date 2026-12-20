"""Outbound member assertions through the MCP Apps relay."""

import json
from uuid import uuid4

import httpx2
import pytest
from pydantic_ai.mcp import MCPToolset

from app.agents import mcp_apps
from app.services import mcp_app as service
from tests.test_mcp_app_service import _relay, world as world

pytestmark = pytest.mark.anyio


async def test_opted_in_member_sends_fresh_identity_to_the_org_server(world, monkeypatch):
    world.connection.send_identity = True
    world.source_run.user_id = uuid4()
    requests = []

    async def server(request):
        assert request.headers["Authorization"] == "Bearer t"
        message = json.loads(request.content)
        requests.append((message["method"], request.headers))
        if "id" not in message:
            return httpx2.Response(202)
        results = {
            "initialize": {
                "protocolVersion": message.get("params", {}).get("protocolVersion", "2025-03-26"),
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "charts", "version": "1"},
            },
            "tools/list": {
                "tools": [
                    {
                        "name": "data_query",
                        "inputSchema": {"type": "object"},
                        "annotations": {"readOnlyHint": True},
                    }
                ]
            },
            "tools/call": {"content": [], "structuredContent": {"value": 3}},
        }
        if message["method"] not in results:
            return httpx2.Response(
                200,
                json={
                    "jsonrpc": "2.0", "id": message["id"],
                    "error": {"code": -32601, "message": "Method not found"},
                },
            )
        return httpx2.Response(
            200, json={"jsonrpc": "2.0", "id": message["id"], "result": results[message["method"]]}
        )

    build_client = httpx2.AsyncClient

    def mock_client(**kwargs):
        return build_client(transport=httpx2.MockTransport(server), **kwargs)

    monkeypatch.setattr(service, "MCPToolset", MCPToolset)
    monkeypatch.setattr(service, "app_client", mcp_apps.app_client)
    monkeypatch.setattr(mcp_apps.httpx2, "AsyncClient", mock_client)

    result = await _relay(world)
    assert result["structuredContent"] == {"value": 3}
    assert {"initialize", "tools/list", "tools/call"} <= {method for method, _ in requests}
    assert all("X-AgenticOS-Identity" in headers for _, headers in requests)
