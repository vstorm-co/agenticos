"""The housekeeping tools: one public API call each, every write waiting for its person."""

import ast
import uuid
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import JsonValue, TypeAdapter

from app.core.platform_tool_policy import ALWAYS_ASKS, confirms_with_its_person
from app.services.platform_mcp import platform_tool_catalog
from app.services.platform_mcp._housekeeping import (
    ACTIONS,
    REASONS,
    housekeeping_operations,
)
from tests.test_platform_mcp_tools import _reachable

pytestmark = pytest.mark.anyio

AGENT = uuid.UUID("00000000-0000-4000-8000-0000000000a1")
ITEM = uuid.UUID("00000000-0000-4000-8000-0000000000b1")
SOURCE = uuid.UUID("00000000-0000-4000-8000-0000000000c1")
WRITES = {
    "archive_agent",
    "archive_routine",
    "archive_knowledge_base",
    "archive_skill",
    "archive_mcp_connection",
    "archive_workflow",
    "archive_skill_fork",
    "deactivate_channel_bot",
    "archive_watch",
    "update_knowledge_source",
    "keep_resource",
}
HOUSEKEEPING_TARGETS = (
    "agent",
    "routine",
    "watch",
    "knowledge",
    "skill",
    "mcp",
    "connection",
    "workflow",
    "channel",
    "bot",
    "eval_suite",
)


@pytest.fixture
def api() -> MagicMock:
    stub = MagicMock()
    stub.request = AsyncMock(return_value={"id": str(ITEM)})
    return stub


@pytest.fixture
def server(api: MagicMock) -> FastMCP:
    server = FastMCP(name="test")
    for _name, function, _writes in housekeeping_operations(api):
        server.tool(function)
    return server


CALLS: list[tuple[str, dict[str, Any], tuple[str, str, dict[str, Any] | None]]] = [
    ("archive_agent", {"agent_id": str(AGENT)}, ("POST", f"/agents/{AGENT}/archive", None)),
    (
        "archive_routine",
        {"agent_id": str(AGENT), "routine_id": str(ITEM)},
        ("POST", f"/agents/{AGENT}/triggers/{ITEM}/archive", None),
    ),
    ("archive_knowledge_base", {"kb_id": str(ITEM)}, ("POST", f"/kb/{ITEM}/archive", None)),
    ("archive_skill", {"skill_id": str(ITEM)}, ("POST", f"/skills/{ITEM}/archive", None)),
    (
        "archive_mcp_connection",
        {"connection_id": str(ITEM), "personal": True},
        ("POST", f"/me/mcp-connections/{ITEM}/archive", None),
    ),
    (
        "archive_mcp_connection",
        {"connection_id": str(ITEM), "personal": False},
        ("POST", f"/mcp-connections/{ITEM}/archive", None),
    ),
    ("archive_workflow", {"workflow_id": str(ITEM)}, ("POST", f"/workflows/{ITEM}/archive", None)),
    (
        "archive_skill_fork",
        {"skill_id": str(AGENT), "fork_id": str(ITEM)},
        ("POST", f"/skills/{AGENT}/forks/{ITEM}/archive", None),
    ),
    (
        "deactivate_channel_bot",
        {"bot_id": str(ITEM)},
        ("POST", f"/channels/bots/{ITEM}/deactivate", None),
    ),
    ("archive_watch", {"watch_id": str(ITEM)}, ("POST", f"/me/watches/{ITEM}/archive", None)),
    (
        "update_knowledge_source",
        {"kb_id": str(ITEM), "source_id": str(SOURCE), "active": False},
        ("PATCH", f"/kb/{ITEM}/sync-sources/{SOURCE}", {"is_active": False}),
    ),
    (
        "update_knowledge_source",
        {"kb_id": str(ITEM), "source_id": str(SOURCE), "schedule_minutes": 1440},
        ("PATCH", f"/kb/{ITEM}/sync-sources/{SOURCE}", {"schedule_minutes": 1440}),
    ),
    (
        "keep_resource",
        {
            "resource_type": "routine",
            "resource_id": str(ITEM),
            "reason": "seasonal",
            "duration": "3m",
        },
        (
            "POST",
            "/housekeeping/keeps",
            {
                "resource_type": "routine",
                "resource_id": str(ITEM),
                "reason": "seasonal",
                "duration": "3m",
            },
        ),
    ),
    (
        "keep_resource",
        {
            "resource_type": "knowledge_base",
            "resource_id": str(ITEM),
            "reason": "other",
            "duration": "never",
            "note": "Audit season",
        },
        (
            "POST",
            "/housekeeping/keeps",
            {
                "resource_type": "knowledge_base",
                "resource_id": str(ITEM),
                "reason": "other",
                "duration": "never",
                "note": "Audit season",
            },
        ),
    ),
]


@pytest.mark.parametrize(("tool", "arguments", "call"), CALLS)
async def test_each_write_is_one_public_api_call(
    server: FastMCP,
    api: MagicMock,
    tool: str,
    arguments: dict[str, Any],
    call: tuple[str, str, dict[str, Any] | None],
) -> None:
    await server.call_tool(tool, arguments)

    method, path, body = call
    api.request.assert_awaited_once_with(method, path, json=body, params=None)
    assert _reachable(method, path), f"no route the platform's tools may call: {method} {path}"


@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/housekeeping/summary"), ("GET", "/housekeeping/findings")],
)
def test_the_listing_reaches_routes_the_platform_s_tools_may_call(method: str, path: str) -> None:
    assert _reachable(method, path)


async def test_a_sync_source_update_with_nothing_to_change_is_refused(
    server: FastMCP, api: MagicMock
) -> None:
    with pytest.raises(ToolError, match="Pass active, schedule_minutes or both"):
        await server.call_tool(
            "update_knowledge_source", {"kb_id": str(ITEM), "source_id": str(SOURCE)}
        )
    api.request.assert_not_awaited()


def _finding(**overrides: Any) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "resource_type": "routine",
        "resource_id": str(ITEM),
        "parent_id": str(AGENT),
        "resource_name": "Weekly report",
        "rule": "routine_unread",
        "reason_key": "output_unread",
        "params": {"days": 41},
        "estimated_monthly_usd": "3.20",
        "personal": False,
        "evidence_as_of": "2026-12-08T03:00:00Z",
        "first_seen_at": "2026-12-01T03:00:00Z",
        "snoozed_until": None,
        **overrides,
    }


def _items(result: dict[str, JsonValue]) -> list[dict[str, JsonValue]]:
    return TypeAdapter(list[dict[str, JsonValue]]).validate_python(result["items"])


def _listing(
    api: MagicMock, findings: list[dict[str, Any]], total: int, *, enabled: bool = True
) -> None:
    summary = {
        "items": [{"resource_type": "routine", "count": total}] if total else [],
        "as_of": "2026-12-08T03:00:00Z",
        "money_visible": True,
        "enabled": enabled,
    }

    async def answer(method: str, path: str, **_: object) -> dict[str, Any]:
        if path == "/housekeeping/summary":
            return summary
        return {"items": findings, "total": total, "as_of": summary["as_of"]}

    api.request = AsyncMock(side_effect=answer)


async def test_a_suggestion_says_why_and_which_tools_act_on_it(api: MagicMock) -> None:
    _listing(api, [_finding()], total=1)
    tools = {name: function for name, function, _ in housekeeping_operations(api)}

    result = await tools["list_housekeeping_suggestions"]()

    assert api.request.await_args_list[1].kwargs["params"] == {"limit": 10, "skip": 0}
    assert result["by_type"] == [{"resource_type": "routine", "count": 1}]
    assert result["money_visible"] is True
    assert result["enabled"] is True
    assert "next_skip" not in result
    [item] = _items(result)
    assert item["reason"] == "Nobody reads what it produces."
    assert item["parent_id"] == str(AGENT)
    assert item["since"] == "2026-12-01T03:00:00Z"
    assert item["actions"] == ["update_routine", "archive_routine", "keep_resource"]
    assert item["link"] == "/routines?show=review"
    assert "delete_in_console" not in item


async def test_housekeeping_switched_off_is_told_apart_from_nothing_to_clean(
    api: MagicMock,
) -> None:
    _listing(api, [], total=0, enabled=False)
    tools = {name: function for name, function, _ in housekeeping_operations(api)}

    result = await tools["list_housekeeping_suggestions"]()

    assert result["enabled"] is False
    assert (result["total"], result["items"], result["by_type"]) == (0, [], [])


async def test_a_delete_suggestion_offers_no_tool_and_points_to_the_console(
    api: MagicMock,
) -> None:
    _listing(api, [_finding(rule="archived_long", reason_key="archived_long")], total=1)
    tools = {name: function for name, function, _ in housekeeping_operations(api)}

    [item] = _items(await tools["list_housekeeping_suggestions"]())

    assert item["actions"] == []
    assert item["delete_in_console"] is True


async def test_a_sync_suggestion_offers_the_source_update_first(api: MagicMock) -> None:
    finding = _finding(
        resource_type="knowledge_base",
        parent_id=None,
        rule="kb_sync_cadence",
        reason_key="synced_more_than_searched",
        params={"source_id": str(SOURCE), "proposed_schedule_minutes": 1440},
    )
    _listing(api, [finding], total=1)
    tools = {name: function for name, function, _ in housekeeping_operations(api)}

    [item] = _items(await tools["list_housekeeping_suggestions"]())

    assert item["actions"] == [
        "update_knowledge_source",
        "archive_knowledge_base",
        "keep_resource",
    ]


@pytest.mark.parametrize(
    ("resource_type", "rule", "reason_key", "actions"),
    [
        ("skill_fork", "fork_unused", "fork_unused", ["archive_skill_fork", "keep_resource"]),
        ("channel_bot", "bot_unused", "no_message", ["deactivate_channel_bot", "keep_resource"]),
        (
            "watch",
            "routine_unread",
            "output_unread",
            ["update_watch", "archive_watch", "keep_resource"],
        ),
        (
            "agent",
            "agent_archived_bindings",
            "archived_bindings",
            ["update_agent_draft", "keep_resource"],
        ),
    ],
)
async def test_a_fork_a_bot_and_a_watch_are_offered_what_the_console_offers(
    api: MagicMock, resource_type: str, rule: str, reason_key: str, actions: list[str]
) -> None:
    finding = _finding(resource_type=resource_type, rule=rule, reason_key=reason_key)
    _listing(api, [finding], total=1)
    tools = {name: function for name, function, _ in housekeeping_operations(api)}

    [item] = _items(await tools["list_housekeeping_suggestions"]())

    assert item["actions"] == actions


@pytest.mark.parametrize(
    ("is_default", "actions"),
    [
        (False, ["update_knowledge_source", "archive_knowledge_base", "keep_resource"]),
        (True, ["update_knowledge_source", "keep_resource"]),
    ],
)
async def test_an_unsearched_base_with_scheduled_sources_is_offered_a_pause(
    api: MagicMock, is_default: bool, actions: list[str]
) -> None:
    finding = _finding(
        resource_type="knowledge_base",
        parent_id=None,
        rule="knowledge_unsearched",
        reason_key="not_searched",
        params={"days": 60, "is_default": is_default, "source_ids": [str(SOURCE)]},
    )
    _listing(api, [finding], total=1)
    tools = {name: function for name, function, _ in housekeeping_operations(api)}

    [item] = _items(await tools["list_housekeeping_suggestions"]())

    assert item["actions"] == actions


async def test_the_default_knowledge_base_is_not_offered_an_archive(api: MagicMock) -> None:
    finding = _finding(
        resource_type="knowledge_base",
        parent_id=None,
        rule="knowledge_unsearched",
        reason_key="not_searched",
        params={"days": 60, "is_default": True},
    )
    _listing(api, [finding], total=1)
    tools = {name: function for name, function, _ in housekeeping_operations(api)}

    [item] = _items(await tools["list_housekeeping_suggestions"]())

    assert item["actions"] == ["keep_resource"]


@pytest.mark.parametrize(
    "reason_key", ["no_real_run", "not_loaded", "not_called", "no_message", "personal_not_called"]
)
def test_an_inactivity_reason_keeps_its_window(reason_key: str) -> None:
    """These rules see a window ending at `params.since`, not the resource's whole life."""
    assert "since params.since" in REASONS[reason_key]


@pytest.mark.parametrize(
    ("resource_type", "rule", "reason_key"),
    [
        ("workflow", "workflow_no_history", "never_published"),
        ("model_profile", "model_profile_no_history", "model_never_used"),
        ("secret", "secret_unreferenced", "unreferenced"),
    ],
)
async def test_the_newer_delete_suggestions_stay_in_the_console(
    api: MagicMock, resource_type: str, rule: str, reason_key: str
) -> None:
    finding = _finding(
        resource_type=resource_type, parent_id=None, rule=rule, reason_key=reason_key
    )
    _listing(api, [finding], total=1)
    tools = {name: function for name, function, _ in housekeeping_operations(api)}

    [item] = _items(await tools["list_housekeeping_suggestions"]())

    assert (item["actions"], item["delete_in_console"]) == ([], True)
    assert item["link"] is not None


async def test_a_change_only_the_console_makes_offers_only_a_keep(api: MagicMock) -> None:
    finding = _finding(
        resource_type="api_key", parent_id=None, rule="api_key_unused", reason_key="unused"
    )
    _listing(api, [finding], total=1)
    tools = {name: function for name, function, _ in housekeeping_operations(api)}

    [item] = _items(await tools["list_housekeeping_suggestions"]())

    assert item["actions"] == ["keep_resource"]
    assert "delete_in_console" not in item


@pytest.mark.parametrize(
    ("params", "actions"),
    [
        (
            {"cheaper_profile_id": str(uuid.uuid4())},
            ["update_agent_draft", "keep_resource"],
        ),
        (
            {"cheaper_model": "claude-sonnet-5", "cheaper_provider": "anthropic"},
            ["create_model_profile", "update_agent_draft", "keep_resource"],
        ),
    ],
)
async def test_a_costly_model_is_switched_in_the_agents_draft(
    api: MagicMock, params: dict[str, str], actions: list[str]
) -> None:
    finding = _finding(
        resource_type="agent",
        parent_id=None,
        rule="agent_expensive_model",
        reason_key="expensive_model",
        params={"runs": 3, "profile": "Opus", "cheaper_profile": "Sonnet", **params},
    )
    _listing(api, [finding], total=1)
    tools = {name: function for name, function, _ in housekeeping_operations(api)}

    [item] = _items(await tools["list_housekeeping_suggestions"]())

    assert item["actions"] == actions


async def test_a_scheduled_eval_suite_is_answered_through_its_agent(api: MagicMock) -> None:
    finding = _finding(
        resource_type="eval_suite",
        rule="eval_schedule_unchanged",
        reason_key="schedule_unchanged",
        params={"runs": 20, "changed": 1, "unchanged": 19, "days": 30, "agent_id": str(AGENT)},
    )
    _listing(api, [finding], total=1)
    tools = {name: function for name, function, _ in housekeeping_operations(api)}

    [item] = _items(await tools["list_housekeeping_suggestions"]())

    assert item["actions"] == ["update_eval_suite", "keep_resource"]
    assert (item["parent_id"], item["link"]) == (str(AGENT), "/evals?show=review")


async def test_a_type_or_reason_this_side_does_not_know_still_lists(api: MagicMock) -> None:
    _listing(
        api,
        [_finding(resource_type="something_new", reason_key="new_reason", parent_id=None)],
        total=3,
    )
    tools = {name: function for name, function, _ in housekeeping_operations(api)}

    result = await tools["list_housekeeping_suggestions"](resource_type="routine", limit=1)

    assert api.request.await_args_list[1].kwargs["params"] == {
        "limit": 1,
        "skip": 0,
        "resource_type": "routine",
    }
    [item] = _items(result)
    assert (item["reason"], item["actions"], item["link"]) == ("new_reason", [], "/dashboard")
    assert result["next_skip"] == 1


def _values(node: ast.expr) -> set[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return {node.value}
    if isinstance(node, ast.IfExp):
        return _values(node.body) | _values(node.orelse)
    return set()


def _emitted_reason_keys() -> set[str]:
    root = Path(__file__).resolve().parents[1] / "app" / "services" / "housekeeping"
    keys: set[str] = set()
    for module in root.glob("*.py"):
        for node in ast.walk(ast.parse(module.read_text())):
            if isinstance(node, ast.keyword) and node.arg == "reason_key":
                keys |= _values(node.value)
    return keys


def test_every_reason_the_engine_raises_has_a_sentence() -> None:
    emitted = _emitted_reason_keys()

    assert {"output_unread", "archived_long", "deactivated_long", "model_never_used"} <= emitted
    assert emitted - REASONS.keys() == set()
    # An API key's reason is picked into a variable before the call the AST reads.
    assert {"never_used", "unused"} <= REASONS.keys()


def test_every_action_names_a_tool_of_the_server() -> None:
    names = {tool.name for tool in platform_tool_catalog()}

    for actions in ACTIONS.values():
        assert set(actions) <= names


@pytest.mark.security
class TestNothingHereActsUnasked:
    def test_every_write_and_every_pause_or_cadence_change_always_asks(self) -> None:
        catalog = {tool.name: tool for tool in platform_tool_catalog()}

        for name in WRITES | {"update_routine", "update_eval_suite", "update_watch"}:
            assert catalog[name].writes and catalog[name].always_asks, name
            assert confirms_with_its_person(name), name
        assert not catalog["list_housekeeping_suggestions"].writes

    def test_no_housekeeping_tool_deletes(self) -> None:
        assert {name for name, _, _ in housekeeping_operations(MagicMock())} == WRITES | {
            "list_housekeeping_suggestions"
        }
        assert WRITES <= ALWAYS_ASKS
        assert not any(name.startswith(("delete_", "discard_", "end_")) for name in WRITES)

    def test_the_only_deletes_of_a_housekeeping_target_are_the_pinned_ones(self) -> None:
        """Deleting is the console's; these predate housekeeping and always ask."""
        removals = {
            tool.name
            for tool in platform_tool_catalog()
            if tool.name.startswith(("delete_", "discard_"))
            and any(target in tool.name for target in HOUSEKEEPING_TARGETS)
        }

        assert removals == {"delete_routine", "delete_watch", "discard_agent_draft"}
        assert removals <= ALWAYS_ASKS
