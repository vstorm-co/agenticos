"""Only a command in a matching executor needs a retained GUI directory."""

import json
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Literal
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest

from app.core.exceptions import EnvironmentCapacityError
from app.db.models.project import Project
from app.services import conversation_environment_agent as adapter
from app.services import conversation_environment_project_files as files
from app.services.conversation_environment_policy import EnvironmentNotReady
from app.services.platform_mcp._projects import ProjectMcpContext, project_tools
from tests.test_conversation_environment_agent_coordinator import case as case
from tests.test_run_project_workspace import setup as setup

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
def project_case(case, monkeypatch):
    case.owner.kind = "desktop"
    project = Project(id=uuid4(), workspace_generation=uuid4())
    admitted = replace(case.resolved.authority, project=project)
    monkeypatch.setattr(adapter, "authority", AsyncMock(return_value=admitted))
    case.owner.environment_id = case.row.id
    case.owner.acquire = AsyncMock(return_value=True)
    lookup = AsyncMock(return_value=f"/project/{uuid4()}")
    monkeypatch.setattr(files, "directory", lookup)
    return case, project, admitted, lookup


async def test_actual_project_operation_uses_ready_directory_under_original_binding(project_case):
    case, project, _, lookup = project_case
    binding_id = uuid4()
    result = await case.owner.project_directory(
        binding_id, project.id, project.workspace_generation
    )
    assert result == lookup.return_value
    lookup.assert_awaited_once()
    assert lookup.await_args.kwargs["binding_id"] == binding_id
    assert lookup.await_args.kwargs["environment_id"] == case.row.id
    assert lookup.await_args.kwargs["project_id"] == project.id
    case.owner.acquire.assert_awaited_once()


@pytest.mark.parametrize("changed", ["target", "missing_project", "project", "generation"])
async def test_changed_selection_refuses_before_provider_adoption(
    project_case, monkeypatch, changed
):
    case, project, admitted, lookup = project_case
    if changed == "target":
        admitted = replace(admitted, execution_target="project")
    elif changed == "missing_project":
        admitted = replace(admitted, project=None)
    elif changed == "project":
        admitted = replace(
            admitted, project=Project(id=uuid4(), workspace_generation=project.workspace_generation)
        )
    else:
        admitted = replace(admitted, project=Project(id=project.id, workspace_generation=uuid4()))
    monkeypatch.setattr(adapter, "authority", AsyncMock(return_value=admitted))
    with pytest.raises(EnvironmentNotReady, match="different Project selection"):
        await case.owner.project_directory(uuid4(), project.id, project.workspace_generation)
    case.owner.acquire.assert_not_awaited()
    lookup.assert_not_awaited()


@pytest.mark.parametrize("missing_id", [False, True])
async def test_unavailable_owned_target_never_returns_a_run_path(project_case, missing_id):
    case, project, _, lookup = project_case
    if missing_id:
        case.owner.environment_id = None
    else:
        case.owner.acquire.return_value = False
    with pytest.raises(EnvironmentNotReady, match="No retained desktop"):
        await case.owner.project_directory(uuid4(), project.id, project.workspace_generation)
    lookup.assert_not_awaited()


async def test_desktop_mount_waits_for_a_command_in_the_agent_executor(
    setup: SimpleNamespace, tmp_path: Path
) -> None:
    from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace

    selector = setup.selector
    selector.original = Workspace(LocalWorkspaceBackend(tmp_path))
    selector.agent_execution_available = True
    selector.filesystem_binding_id = uuid4()
    selector._project_mount = SimpleNamespace(directory=AsyncMock(), close=AsyncMock())
    prepare = AsyncMock(return_value=f"/project/{uuid4()}")
    selector.environment_project_directory = prepare
    await selector.select(setup.guard.return_value.id)
    await selector.write_file("source.txt", "same canonical file")
    assert "same canonical file" in await selector.read_text_file("source.txt")
    prepare.assert_not_awaited()

    result = await selector.run(
        [sys.executable, "-c", "import os; print(os.environ['PROJECT_DIR'])"],
        timeout=5,
    )
    assert result.stdout.strip() == prepare.return_value
    prepare.assert_awaited_once_with(
        selector.filesystem_binding_id, selector.project_id, selector.project_generation, None
    )
    selector._project_mount.directory.assert_not_awaited()
    await selector.close_agent(keep_spills=False)


@pytest.mark.parametrize("target", ["agent", "project"])
@pytest.mark.parametrize("failure", ["capacity", "provider"])
async def test_project_listing_is_independent_of_desktop_availability(
    setup: SimpleNamespace, target: Literal["agent", "project"], failure: str
) -> None:
    selector = setup.selector
    project = setup.guard.return_value
    project.backend = "service"
    selector.filesystem_binding_id = uuid4()
    await selector.select(project.id)
    if target == "project":
        await selector.select_execution("project")
    prepare = AsyncMock(
        side_effect=(
            EnvironmentCapacityError(message="End another environment before opening a new one.")
            if failure == "capacity"
            else httpx.HTTPStatusError(
                "desktop unavailable",
                request=httpx.Request("GET", "https://example.invalid/desktop"),
                response=httpx.Response(503),
            )
        )
    )
    selector.environment_project_directory = prepare
    await setup.project.write_text("demo.md", "synthetic")
    tools = {tool.name: tool for tool in project_tools(ProjectMcpContext(selector))}
    result = await tools["list_current_project_files"].function(path=".")
    prepare.assert_not_awaited()
    assert [entry["name"] for entry in json.loads(result)["items"]] == ["demo.md"]
    setup.service.open_project.assert_awaited_once()
    setup.service.close.assert_awaited_once()
