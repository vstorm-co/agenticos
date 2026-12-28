"""Project tools keep author control and delegate only through the admitted port."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic_ai import RunContext
from pydantic_ai.models.test import TestModel as ModelForTests
from pydantic_ai.usage import RunUsage
from pydantic_ai.workspaces import WorkspaceUnavailableError

from app.agents.capabilities import get
from app.agents.mcp import NEEDS_APPROVAL, PLATFORM_TOOL, platform_spec
from app.agents.spec import AgentSpec, PlatformMcpServerRef, SpecialistSpec
from app.agents.tool_errors import ToolErrorEnvelope
from app.core.exceptions import AuthorizationError, BadRequestError
from app.services.platform_mcp import agent_platform_tool_catalog, platform_tool_catalog
from app.services.platform_mcp._projects import (
    ProjectMcpContext,
    project_mcp_toolset,
    project_tools,
)

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
def port() -> SimpleNamespace:
    return SimpleNamespace(
        search=AsyncMock(return_value="matches"),
        select=AsyncMock(return_value="selected"),
        files=AsyncMock(return_value="files"),
        read_text_file=AsyncMock(return_value="text"),
        csv_header=AsyncMock(return_value="header"),
        write_file=AsyncMock(return_value="saved"),
        transfer_file=AsyncMock(return_value="receipt"),
    )


@pytest.mark.parametrize(
    "name,args,method",
    [
        ("search_projects", ("XYZ", 3), "search"),
        ("select_project_context", (uuid4(),), "select"),
        ("list_current_project_files", ("notes",), "files"),
        ("read_current_project_file", ("notes/a.md",), "read_text_file"),
        ("inspect_current_project_csv", ("mail.csv", ";"), "csv_header"),
        ("write_current_project_file", ("notes/a.md", "agreed"), "write_file"),
        ("transfer_project_file", ("to_agent", "input.bin", "input.bin", None), "transfer_file"),
    ],
)
async def test_tools_keep_the_admitted_port(
    port: SimpleNamespace, name: str, args: tuple[str | int | UUID, ...], method: str
) -> None:
    tool = {tool.name: tool for tool in project_tools(ProjectMcpContext(port))}[name]
    answer = await tool.function(*args)
    call = getattr(port, method)
    assert answer == call.return_value
    call.assert_awaited_once_with(*args)


async def test_listing_failure_reports_status_without_exposing_provider_details(
    port: SimpleNamespace,
) -> None:
    port.files.side_effect = httpx.HTTPStatusError(
        "private diagnostic",
        request=httpx.Request("GET", "https://example.invalid/private"),
        response=httpx.Response(502, text="private response"),
    )
    answer = await {tool.name: tool for tool in project_tools(ProjectMcpContext(port))}[
        "list_current_project_files"
    ].function()
    error = ToolErrorEnvelope.model_validate_json(answer).error
    assert error.tool == "list_current_project_files" and error.recovery == "stop"
    assert "HTTP 502" in error.message and "contents are unknown" in error.message
    assert "private" not in answer
    port.files.assert_awaited_once_with(".")


async def test_no_port_is_an_explicit_refusal_and_no_external_work() -> None:
    assert (
        "unavailable"
        in await {tool.name: tool for tool in project_tools(ProjectMcpContext())}[
            "select_project_context"
        ].function()
    )


@pytest.mark.parametrize(
    "error,message",
    [
        (AuthorizationError(message="Access revoked"), "Access revoked"),
        (PermissionError("Denied"), "Denied"),
        (WorkspaceUnavailableError("Not retained"), "Not retained"),
        (FileNotFoundError("private provider path"), "project path is missing"),
        (IsADirectoryError("private provider path"), "project path is missing"),
        (NotADirectoryError("private provider path"), "project path is missing"),
    ],
)
async def test_refusals_do_not_ask_the_model_to_retry_or_leak_missing_provider_paths(
    port: SimpleNamespace, error: Exception, message: str
) -> None:
    port.read_text_file.side_effect = error
    answer = await {tool.name: tool for tool in project_tools(ProjectMcpContext(port))}[
        "read_current_project_file"
    ].function("notes.txt")
    assert message in answer
    assert "private provider path" not in answer


def test_projects_only_appear_in_the_agent_mcp_catalog() -> None:
    with pytest.raises(BadRequestError):
        get("projects")
    workspace = {tool.name for tool in project_tools(ProjectMcpContext())}
    public = {tool.name for tool in platform_tool_catalog()}
    assert len(workspace) == 8 and not (workspace & public)
    assert {tool.name for tool in agent_platform_tool_catalog()} == public | workspace


async def test_mcp_lists_only_admitted_tools_and_calls_the_live_workspace(
    port: SimpleNamespace,
) -> None:
    context = ProjectMcpContext()
    binding = platform_spec(
        "test",
        approval="writes",
        allowed_tools=[
            "list_current_project_files",
            "transfer_project_file",
            "search_projects",
            "present_project_file",
        ],
        tool_approval={"search_projects": "required"},
    )
    server = project_mcp_toolset(context, binding)
    assert server is not None
    ctx = RunContext(deps=None, model=ModelForTests(), usage=RunUsage())
    context.port = port
    card = '{"presented_file":{"path":"docs/a.xlsx"}}'
    port.present = AsyncMock(return_value=card)
    async with server:
        tools = await server.get_tools(ctx)
        assert set(tools) == {f"agenticos_{name}" for name in binding.allowed_tools or []}
        for name, tool in tools.items():
            assert tool.tool_def.sequential
            metadata = tool.tool_def.metadata or {}
            assert metadata[PLATFORM_TOOL]
            assert metadata[NEEDS_APPROVAL] == (
                name in {"agenticos_transfer_project_file", "agenticos_search_projects"}
            )
        name = "agenticos_present_project_file"
        assert await server.call_tool(name, {"path": "docs/a.xlsx"}, ctx, tools[name]) == card
        name = "agenticos_list_current_project_files"
        answer = await server.call_tool(name, {"path": "docs"}, ctx, tools[name])
        assert "files" in str(answer)
        port.files.assert_awaited_once_with("docs")
    assert (
        project_mcp_toolset(
            context, platform_spec("test", approval="writes", allowed_tools=["list_projects"])
        )
        is None
    )


def test_stored_projects_do_not_grant_mcp_or_broaden_an_allowlist() -> None:
    legacy = {"name": "Legacy", "capabilities": [{"id": "projects", "approval": "required"}]}
    bare = AgentSpec.model_validate(legacy)
    assert not bare.capabilities and not bare.mcp_servers
    assert not SpecialistSpec.model_validate(
        {**legacy, "description": "A helper", "instructions": "Help."}
    ).capabilities
    old = AgentSpec.model_validate(
        {
            **legacy,
            "mcp_servers": [
                {
                    "account": "platform",
                    "allowed_tools": ["read_current_project_file", "get_project"],
                }
            ],
        }
    )
    assert not old.capabilities
    [ref] = old.mcp_servers
    assert isinstance(ref, PlatformMcpServerRef)
    assert ref.allowed_tools == ["read_current_project_file", "get_project"]
    assert ref.tool_approval == {"read_current_project_file": "required"}
    assert AgentSpec.from_yaml(old.to_yaml()) == old


@pytest.mark.parametrize("allowed", [None, ["get_project", "select_project_context"]])
def test_disabled_binding_stays_disabled(allowed: list[str] | None) -> None:
    agent = AgentSpec.model_validate(
        {
            "name": "Legacy",
            "capabilities": [{"id": "projects", "enabled": False}],
            "mcp_servers": [{"account": "platform", "allowed_tools": allowed}],
        }
    )
    [ref] = agent.mcp_servers
    assert isinstance(ref, PlatformMcpServerRef)
    assert ref.allowed_tools and "get_project" in ref.allowed_tools
    assert "select_project_context" not in ref.allowed_tools


async def test_a_project_file_is_presented_through_a_port_that_can_present(
    port: SimpleNamespace,
) -> None:
    port.present = AsyncMock(return_value="card")
    answer = await {tool.name: tool for tool in project_tools(ProjectMcpContext(port))}[
        "present_project_file"
    ].function("out/a.xlsx")
    assert answer == "card"
    port.present.assert_awaited_once_with("out/a.xlsx", project=True)


@pytest.mark.parametrize("location,project", [("workspace", False), ("project", True)])
async def test_present_file_names_where_the_file_is_kept(location: str, project: bool) -> None:
    from app.agents.capabilities.sandbox._present import present_tools

    presenter = SimpleNamespace(present=AsyncMock(return_value="card"))
    answer = await present_tools(presenter).tools["present_file"].function("a.pdf", location)
    assert answer == "card"
    presenter.present.assert_awaited_once_with("a.pdf", project=project)


@pytest.mark.parametrize(
    "error,message",
    [
        (FileNotFoundError("/srv/x"), "No file exists"),
        (NotADirectoryError("/srv/x"), "No file exists"),
        (PermissionError("Denied"), "Denied"),
        (WorkspaceUnavailableError("Not retained"), "Not retained"),
    ],
)
async def test_presenting_refusals_are_sentences_without_the_provider_path(
    error: Exception, message: str
) -> None:
    from app.agents.capabilities.sandbox._present import presented

    presenter = SimpleNamespace(present=AsyncMock(side_effect=error))
    answer = await presented(presenter, "a.pdf", project=False)
    assert message in answer
    assert "/srv/x" not in answer
