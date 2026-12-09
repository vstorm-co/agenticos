"""The operator's platform tools: each one public API call, made as the caller (#3904)."""

import re
import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.exceptions import ValidationError as MCPValidationError

from app.core.platform_tool_policy import ALWAYS_ASKS, DEFAULT_APPROVAL_FREE
from app.schemas.agent import PlatformToolGroup
from app.schemas.table_view import TableViewConfig
from app.services.platform_mcp import platform_tool_catalog
from app.services.platform_mcp._operator import operator_tools
from app.services.platform_mcp._tools import platform_tools

pytestmark = pytest.mark.anyio

TABLE = uuid.UUID("00000000-0000-4000-8000-0000000000d1")
VIEW = uuid.UUID("00000000-0000-4000-8000-0000000000d2")
TASK = uuid.UUID("00000000-0000-4000-8000-0000000000d3")
APPROVAL = uuid.UUID("00000000-0000-4000-8000-0000000000d4")
COLUMN = uuid.UUID("00000000-0000-4000-8000-0000000000d5")


@pytest.fixture
def api() -> MagicMock:
    stub = MagicMock()
    stub.credential_id.return_value = "unit-caller"
    stub.request = AsyncMock(return_value={"items": [], "total": 0})
    return stub


@pytest.fixture
def server(api: MagicMock) -> FastMCP:
    server = FastMCP(name="test")
    for tool in platform_tools(api):
        server.tool(tool.function)
    return server


CALLS: list[tuple[str, dict[str, Any], tuple[Any, ...]]] = [
    (
        "list_pending_approvals",
        {},
        ("GET", "/approvals", {"json": None, "params": {"limit": 20, "skip": 0}}),
    ),
    (
        "decide_approval",
        {"approval_id": str(APPROVAL), "approved": False, "note": "Not this week"},
        (
            "POST",
            f"/approvals/{APPROVAL}",
            {"json": {"approved": False, "note": "Not this week"}, "params": None},
        ),
    ),
    (
        "create_virtual_table_view",
        {
            "table_id": str(TABLE),
            "name": "Roadmap",
            "kind": "timeline",
            "config": {"timeline": {"start_field": str(COLUMN), "end_field": str(VIEW)}},
            "shared": True,
        },
        (
            "POST",
            f"/tables/{TABLE}/views",
            {
                "json": {
                    "name": "Roadmap",
                    "kind": "timeline",
                    "visibility": "shared",
                    "config": TableViewConfig.model_validate(
                        {"timeline": {"start_field": COLUMN, "end_field": VIEW}}
                    ).model_dump(mode="json"),
                },
                "params": None,
            },
        ),
    ),
    (
        "update_virtual_table_view",
        {"table_id": str(TABLE), "view_id": str(VIEW), "name": "Q1", "shared": False},
        (
            "PATCH",
            f"/tables/{TABLE}/views/{VIEW}",
            {"json": {"name": "Q1", "visibility": "private"}, "params": None},
        ),
    ),
    (
        "update_virtual_table_view",
        {"table_id": str(TABLE), "view_id": str(VIEW), "config": {"group_by": str(COLUMN)}},
        (
            "PATCH",
            f"/tables/{TABLE}/views/{VIEW}",
            {
                "json": {
                    "config": TableViewConfig(group_by=COLUMN).model_dump(mode="json"),
                },
                "params": None,
            },
        ),
    ),
    (
        "set_default_virtual_table_view",
        {"table_id": str(TABLE), "view_id": str(VIEW)},
        ("PATCH", f"/tables/{TABLE}", {"json": {"default_view_id": str(VIEW)}, "params": None}),
    ),
    (
        "set_default_virtual_table_view",
        {"table_id": str(TABLE), "view_id": None},
        ("PATCH", f"/tables/{TABLE}", {"json": {"default_view_id": None}, "params": None}),
    ),
    (
        "archive_virtual_table",
        {"table_id": str(TABLE)},
        ("POST", f"/tables/{TABLE}/archive", {"json": None, "params": None}),
    ),
    (
        "restore_virtual_table",
        {"table_id": str(TABLE)},
        ("POST", f"/tables/{TABLE}/unarchive", {"json": None, "params": None}),
    ),
    (
        "import_virtual_table_records",
        {
            "table_id": str(TABLE),
            "records": [{"external_id": "row-1", "values": {str(COLUMN): "Acme"}}],
            "update_existing": True,
        },
        (
            "POST",
            f"/tables/{TABLE}/records/batch",
            {
                "json": {
                    "records": [{"external_id": "row-1", "values": {str(COLUMN): "Acme"}}],
                    "update_existing": True,
                },
                "params": None,
            },
        ),
    ),
]


@pytest.mark.parametrize(("tool", "arguments", "call"), CALLS)
async def test_each_tool_is_one_public_api_call(
    server: FastMCP, api: MagicMock, tool: str, arguments: dict[str, Any], call: tuple[Any, ...]
) -> None:
    await server.call_tool(tool, arguments)

    method, path, kwargs = call
    api.request.assert_awaited_once()
    assert api.request.await_args.args == (method, path)
    assert api.request.await_args.kwargs == kwargs


async def test_deleting_a_view_reports_it_only_after_the_api_did(
    server: FastMCP, api: MagicMock
) -> None:
    api.request.return_value = None

    result = await server.call_tool(
        "delete_virtual_table_view", {"table_id": str(TABLE), "view_id": str(VIEW)}
    )

    api.request.assert_awaited_once_with("DELETE", f"/tables/{TABLE}/views/{VIEW}")
    assert result.structured_content == {"deleted": True}


async def test_a_task_is_deleted_as_a_record_of_its_own_board(
    server: FastMCP, api: MagicMock
) -> None:
    api.request.side_effect = [{"id": str(TASK), "table_id": str(TABLE)}, None]

    await server.call_tool("delete_task", {"task_id": str(TASK), "expected_revision": 4})

    assert [entry.args for entry in api.request.await_args_list] == [
        ("GET", f"/tasks/{TASK}"),
        ("DELETE", f"/tables/{TABLE}/records/{TASK}"),
    ]
    assert api.request.await_args.kwargs == {"params": {"expected_revision": 4}}


async def test_a_refused_task_read_deletes_nothing(server: FastMCP, api: MagicMock) -> None:
    api.request.side_effect = ToolError("Task not found")

    with pytest.raises(ToolError, match="Task not found"):
        await server.call_tool("delete_task", {"task_id": str(TASK), "expected_revision": 1})

    api.request.assert_awaited_once()


async def test_a_view_config_is_checked_before_the_api_is_called(
    server: FastMCP, api: MagicMock
) -> None:
    with pytest.raises(MCPValidationError, match="start_field"):
        await server.call_tool(
            "create_virtual_table_view",
            {
                "table_id": str(TABLE),
                "name": "Plan",
                "kind": "timeline",
                "config": {"timeline": {"end_field": str(VIEW)}},
            },
        )
    api.request.assert_not_awaited()


async def test_an_empty_import_never_reaches_the_api(server: FastMCP, api: MagicMock) -> None:
    with pytest.raises(MCPValidationError):
        await server.call_tool(
            "import_virtual_table_records", {"table_id": str(TABLE), "records": []}
        )
    api.request.assert_not_awaited()


def _reachable(method: str, path: str) -> bool:
    from app.api.public_api import assistant_operations, public_operations
    from app.core.config import settings
    from app.main import app

    full = f"{settings.API_V1_STR}{path}"
    operations = public_operations(app.routes) | assistant_operations(app.routes)
    return any(
        verb == method.lower() and re.fullmatch(re.sub(r"\{[^}]+\}", "[^/]+", template), full)
        for verb, template in operations
    )


@pytest.mark.parametrize(
    ("method", "path"),
    sorted(
        {(call[0], call[1]) for _tool, _args, call in CALLS}
        | {
            ("DELETE", f"/tables/{TABLE}/views/{VIEW}"),
            ("GET", f"/tasks/{TASK}"),
            ("DELETE", f"/tables/{TABLE}/records/{TASK}"),
        }
    ),
)
def test_every_call_reaches_a_route_its_key_may_call(method: str, path: str) -> None:
    assert _reachable(method, path), f"no public or assistant route answers {method} {path}"


class TestTheirPlaceAndApprovals:
    def test_each_is_on_the_server_with_its_group_and_write_mark(self) -> None:
        catalog = {tool.name: tool for tool in platform_tool_catalog()}

        for name, _function, writes, group in operator_tools(MagicMock()):
            assert catalog[name].writes is writes, name
            assert catalog[name].group is group, name
        assert catalog["decide_approval"].group is PlatformToolGroup.RUNS
        assert catalog["delete_task"].group is PlatformToolGroup.TASKS

    @pytest.mark.security
    def test_deciding_archiving_and_deleting_always_ask(self) -> None:
        for name in (
            "decide_approval",
            "archive_virtual_table",
            "delete_task",
            "delete_virtual_table_view",
        ):
            assert name in ALWAYS_ASKS, name

    def test_a_private_view_is_saved_like_a_draft(self) -> None:
        assert {"create_virtual_table_view", "update_virtual_table_view"} <= DEFAULT_APPROVAL_FREE
        assert {"restore_virtual_table", "set_default_virtual_table_view"} <= DEFAULT_APPROVAL_FREE
        assert "import_virtual_table_records" in ALWAYS_ASKS
