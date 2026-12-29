"""Selecting a project changes files, never the caller's identity or conversation."""

import json
import posixpath
import sys
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from typing import Literal
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic_ai.workspaces import WorkspaceUnavailableError, WrapperWorkspace

from app.agents.audience import RunAudience
from app.core.exceptions import AuthorizationError, BadRequestError, NotFoundError
from app.services import run_project_workspace as module
from app.services.authz import Principal, PrincipalService
from app.services.authz.types import Credential, Execution
from app.services.run_project_workspace import RunProjectWorkspace
from app.services.sandbox_workspace import WorkspaceFlushFailure
from tests.workspaces import document_workspace

pytestmark = [pytest.mark.anyio, pytest.mark.security]


@pytest.fixture
def setup(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    db = MagicMock()

    @asynccontextmanager
    async def session() -> AsyncGenerator[MagicMock]:
        yield db

    monkeypatch.setattr(module, "get_db_context", session)
    monkeypatch.setattr(module.workspace_repo, "get_for_project", AsyncMock(return_value=None))
    member = AsyncMock(
        return_value=SimpleNamespace(
            active_member_role="member",
            account_is_app_admin=False,
            custom_role_id=None,
            role_perms=None,
        )
    )
    guard = AsyncMock(
        return_value=SimpleNamespace(
            id=uuid4(),
            name="HN Wiki",
            backend="state",
            workspace_generation=uuid4(),
            description="Shared reference",
            instructions="Keep the sources.",
            visibility="private",
        )
    )
    project_workspace = document_workspace()
    service = SimpleNamespace(
        open_project=AsyncMock(
            return_value=SimpleNamespace(workspace=project_workspace, row_id=None)
        ),
        close=AsyncMock(return_value=None),
    )
    monkeypatch.setattr(PrincipalService, "for_member", member)
    monkeypatch.setattr(module, "project_for_workspace", guard)
    monkeypatch.setattr(module, "SandboxWorkspaceService", lambda _: service)
    original = document_workspace()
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
        custom_role_id=None,
        role_perms=None,
    )
    selector = RunProjectWorkspace(
        original,
        ctx,
        audience=RunAudience(user_id=ctx.user_id),
        granted_scopes=frozenset({"projects:read", "projects:write"}),
    )
    return SimpleNamespace(
        selector=selector,
        original=original,
        project=project_workspace,
        guard=guard,
        member=member,
        service=service,
        ctx=ctx,
    )


async def test_select_files_and_reset_without_copying_private_content(
    setup: SimpleNamespace,
) -> None:
    await setup.original.write_text("private.txt", "private conversation file")
    await setup.project.write_text("index.md", "project index")
    project_id = uuid4()
    assert "HN Wiki" in await setup.selector.select(project_id)
    setup.guard.return_value.backend = "service"
    await setup.selector.select_execution("project")
    assert setup.service.open_project.await_count == 0
    assert await setup.selector.workspace.read_text("index.md") == "project index"
    assert not await setup.selector.workspace.exists("private.txt")
    await setup.selector.workspace.write_text("report.md", "report")
    assert await setup.project.read_text("report.md") == "report"
    assert not await setup.original.exists("report.md")
    assert "Cleared" in await setup.selector.select(None)
    assert await setup.selector.workspace.read_text("private.txt") == "private conversation file"
    assert setup.selector.ref is None
    await setup.selector.workspace.write_text("local.md", "original workspace")
    assert await setup.original.read_text("local.md") == "original workspace"
    await setup.selector.workspace.remove("local.md")
    assert not await setup.original.exists("local.md")


@pytest.mark.parametrize("unlinked", [True, False])
async def test_no_publisher_or_subjectless_authority(
    setup: SimpleNamespace, unlinked: bool
) -> None:
    selector = RunProjectWorkspace(
        setup.original,
        Principal(
            user_id=setup.ctx.user_id if unlinked else None,
            organization_id=setup.ctx.organization_id,
            active_member_role="owner",
            account_is_app_admin=False,
            execution=Execution.REQUEST,
            credential=Credential.SESSION,
            impersonator_id=None,
            key_scopes=None,
            deployment_admin_granted=False,
            subject_is_publisher_fallback=unlinked,
            custom_role_id=None,
            role_perms=None,
        ),
        audience=RunAudience(user_id=setup.ctx.user_id),
        granted_scopes=frozenset({"projects:read", "projects:write"}),
    )
    with pytest.raises(AuthorizationError):
        await selector.select(uuid4())
    selector.project_id = uuid4()
    with pytest.raises(PermissionError):
        await selector.workspace.read_text("index.md")
    setup.guard.assert_not_awaited()
    setup.service.open_project.assert_not_awaited()


@pytest.mark.parametrize("reassigned", [False, True])
async def test_an_active_project_run_loses_permissions_when_its_custom_role_changes(
    setup: SimpleNamespace, reassigned: bool
) -> None:
    from dataclasses import replace

    from app.core.permissions import CUSTOM_ROLE, Perm, Scope

    original = replace(
        setup.ctx,
        active_member_role=CUSTOM_ROLE,
        custom_role_id=uuid4(),
        role_perms=((Perm.PROJECTS_USE, Scope.ALL),),
    )
    setup.selector.ctx = original
    current = replace(
        original, custom_role_id=uuid4() if reassigned else original.custom_role_id, role_perms=()
    )
    setup.member.return_value = current
    actor = await setup.selector._actor(MagicMock())
    assert actor.custom_role_id == current.custom_role_id
    assert not PrincipalService.holds(actor, Perm.PROJECTS_USE)
    assert PrincipalService.holds(original, Perm.PROJECTS_USE)


async def test_rechecks_membership_role_and_project_on_every_operation(
    setup: SimpleNamespace,
) -> None:
    await setup.selector.select(uuid4())
    assert setup.guard.await_args.args[1].active_member_role == "member"
    assert setup.guard.await_args.args[1].account_is_app_admin is False
    setup.guard.side_effect = NotFoundError(message="Project not found")
    with pytest.raises(PermissionError, match="Project not found"):
        await setup.selector.workspace.write_text("denied.md", "no")
    assert not await setup.project.exists("denied.md")
    setup.guard.side_effect = None
    setup.member.return_value = None
    with pytest.raises(PermissionError, match="membership"):
        await setup.selector.workspace.list_dir(".")
    with pytest.raises(AuthorizationError, match="membership"):
        await setup.selector.select(uuid4())


async def test_routine_source_ceiling_cannot_be_widened(setup: SimpleNamespace) -> None:
    check = MagicMock(side_effect=AuthorizationError(message="Review routine sources first"))
    selector = RunProjectWorkspace(
        setup.original,
        setup.ctx,
        require_project=check,
        audience=RunAudience(user_id=setup.ctx.user_id),
        granted_scopes=frozenset({"projects:read", "projects:write"}),
    )
    with pytest.raises(AuthorizationError, match="routine sources"):
        await selector.select(uuid4())
    assert selector.project_id is None
    setup.service.open_project.assert_not_awaited()
    selector.project_id = uuid4()
    with pytest.raises(PermissionError, match="routine sources"):
        await selector.workspace.exists("index.md")


async def test_project_failure_closes_and_flush_failure_is_not_success(
    setup: SimpleNamespace,
) -> None:
    await setup.selector.select(uuid4())
    setup.guard.return_value.backend = "service"
    await setup.selector.select_execution("project")
    with pytest.raises(FileNotFoundError):
        await setup.selector.workspace.read_text("missing.md")
    assert setup.service.close.await_count > 0
    setup.service.close.return_value = WorkspaceFlushFailure(
        error=SimpleNamespace(message="Concurrent project edit; write not saved")
    )
    with pytest.raises(WorkspaceUnavailableError, match="not saved"):
        await setup.selector.workspace.write_text("report.md", "unsaved")


async def test_filesystem_operations_and_file_only_shell_refusal(setup: SimpleNamespace) -> None:
    await setup.selector.select(uuid4())
    await setup.selector.workspace.make_dir("notes")
    await setup.selector.workspace.write_bytes("notes/a.txt", b"a")
    assert (await setup.selector.workspace.stat("notes/a.txt")).size == 1
    assert (await setup.selector.workspace.list_dir("notes"))[0].name == "a.txt"
    assert await setup.selector.workspace.realpath("notes/a.txt")
    await setup.selector.workspace.remove("notes/a.txt")
    assert not await setup.selector.workspace.exists("notes/a.txt")
    with pytest.raises(WorkspaceUnavailableError, match="files only"):
        await setup.selector.run(["pwd"])


async def test_command_backend_uses_selected_project(setup: SimpleNamespace, tmp_path) -> None:
    from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace

    setup.service.open_project.return_value.workspace = Workspace(LocalWorkspaceBackend(tmp_path))
    setup.guard.return_value.backend = "service"
    setup.selector.time_zone = "Asia/Ho_Chi_Minh"
    await setup.selector.select(uuid4())
    await setup.selector.select_execution("project")
    result = await setup.selector.workspace.run(["/bin/pwd"], timeout=5)
    assert result.exit_code == 0
    assert setup.service.open_project.await_args.kwargs == {"time_zone": "Asia/Ho_Chi_Minh"}
    assert result.stdout.strip() == str(tmp_path.resolve())
    (tmp_path / "subfolder").mkdir()
    result = await setup.selector.workspace.run(["/bin/pwd"], cwd="subfolder", timeout=5)
    assert result.stdout.strip() == str((tmp_path / "subfolder").resolve())


async def test_cancellation_closes_the_project_transport(setup: SimpleNamespace) -> None:
    import asyncio

    entered = asyncio.Event()

    async def wait_for_cancel(path: str) -> bytes:
        entered.set()
        await asyncio.Event().wait()
        return b"unreachable"

    setup.service.open_project.return_value.workspace = MagicMock(
        read_bytes=wait_for_cancel, working_dir=AsyncMock(return_value="/")
    )
    await setup.selector.select(uuid4())
    setup.guard.return_value.backend = "service"
    await setup.selector.select_execution("project")
    task = asyncio.create_task(setup.selector.read_bytes("/index.md"))
    await asyncio.wait_for(entered.wait(), timeout=5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    setup.service.close.assert_awaited_once()


async def test_selection_tool_is_a_barrier_and_returns_refusals() -> None:
    from app.agents.capabilities.sandbox._project import project_tools

    unavailable = project_tools(None).tools["select_project_workspace"]
    assert unavailable.sequential
    assert "unavailable" in await unavailable.function()
    port = SimpleNamespace(project_id=None, select=AsyncMock(return_value="selected"))
    tool = project_tools(port).tools["select_project_workspace"]
    project_id = uuid4()
    assert await tool.function(project_id) == "selected"
    port.select.assert_awaited_once_with(project_id)
    port.select.side_effect = NotFoundError(message="Project not found")
    assert await tool.function(project_id) == "Project not found"


async def test_provider_backend_is_preserved_until_selection(setup: SimpleNamespace) -> None:
    assert setup.selector.workspace.backend is setup.original.backend
    await setup.selector.select(uuid4())
    assert setup.selector.workspace.backend is setup.selector
    await setup.selector.select(None)
    assert setup.selector.workspace.backend is setup.original.backend


async def test_unavailable_project_provider_is_a_controlled_tool_failure(
    setup: SimpleNamespace,
) -> None:
    await setup.selector.select(uuid4())
    setup.guard.return_value.backend = "service"
    await setup.selector.select_execution("project")
    setup.service.open_project.side_effect = NotFoundError(message="Sandbox connection not found")
    with pytest.raises(PermissionError, match="Sandbox connection not found"):
        await setup.selector.workspace.list_dir(".")
    setup.service.close.assert_not_awaited()


async def test_a_stale_read_cannot_overwrite_or_delete_another_project_edit(
    setup: SimpleNamespace,
) -> None:
    await setup.selector.select(uuid4())
    setup.guard.return_value.backend = "service"
    await setup.selector.select_execution("project")
    await setup.project.write_text("report.md", "original")
    await setup.selector.workspace.read_text("report.md")
    await setup.project.write_text("report.md", "another writer")
    with pytest.raises(WorkspaceUnavailableError, match="changed since"):
        await setup.selector.workspace.write_text("report.md", "stale replacement")
    with pytest.raises(WorkspaceUnavailableError, match="changed since"):
        await setup.selector.workspace.remove("report.md")
    assert await setup.project.read_text("report.md") == "another writer"
    await setup.selector.workspace.read_text("report.md")
    await setup.selector.workspace.write_text("report.md", "refreshed replacement")
    assert await setup.project.read_text("report.md") == "refreshed replacement"
    await setup.project.remove("report.md")
    with pytest.raises(WorkspaceUnavailableError, match="changed since"):
        await setup.selector.workspace.write_text("report.md", "resurrected stale file")


async def test_selecting_files_does_not_move_the_agent_command_target(
    setup: SimpleNamespace, tmp_path: Path
) -> None:
    from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace

    agent_root, project_root = (tmp_path / "agent", tmp_path / "project")
    agent_root.mkdir()
    project_root.mkdir()
    (agent_root / "private.txt").write_text("private agent file")
    (project_root / "reference.txt").write_text("project reference")
    setup.selector.original = Workspace(LocalWorkspaceBackend(agent_root))
    setup.selector.agent_execution_available = True
    setup.service.open_project.return_value.workspace = Workspace(
        LocalWorkspaceBackend(project_root)
    )
    setup.guard.return_value.backend = "service"
    selection = await setup.selector.select(uuid4())
    assert '"execution_target": "agent"' in selection
    assert "project reference" in await setup.selector.read_text_file("reference.txt")
    assert await setup.selector.workspace.read_text("private.txt") == "private agent file"
    first = await setup.selector.workspace.run(["/bin/pwd"], timeout=5)
    assert first.stdout.strip() == str(agent_root.resolve())
    assert not (agent_root / "reference.txt").exists()
    assert not (project_root / "private.txt").exists()
    await setup.selector.select_execution("project")
    second = await setup.selector.workspace.run(["/bin/pwd"], timeout=5)
    assert second.stdout.strip() == str(project_root.resolve())


async def test_csv_inspection_uses_only_the_selected_project(
    setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id = uuid4()
    await setup.selector.select(project_id)
    data = b"ID;Body\r\n1;Do not send this to the model"
    await setup.project.write_bytes("mail.csv", data)
    assert json.loads(await setup.selector.csv_header("mail.csv", None)) == {
        "delimiter": ";",
        "project_id": str(project_id),
        "path": "mail.csv",
        "sha256": sha256(data).hexdigest(),
        "size_bytes": len(data),
        "untrusted": {"columns": ["ID", "Body"]},
    }
    monkeypatch.setattr(module.settings, "TABLES_MAX_IMPORT_BYTES", 1)
    with pytest.raises(BadRequestError, match="within the table import limit"):
        await setup.selector.csv_header("mail.csv", ";")


async def test_files_only_agent_has_real_project_files_without_an_executor(
    setup: SimpleNamespace,
) -> None:
    selector = RunProjectWorkspace(
        None,
        setup.ctx,
        audience=RunAudience(user_id=setup.ctx.user_id),
        granted_scopes=frozenset({"projects:read", "projects:write"}),
    )
    await setup.project.write_text("notes.md", "authoritative project content")
    result = await selector.select(uuid4())
    assert '"agent_execution_available": false' in result
    setup.service.open_project.assert_not_awaited()
    assert "authoritative project content" in await selector.read_text_file("notes.md")
    await selector.write_file("draft.md", "agreed draft")
    assert await setup.project.read_text("draft.md") == "agreed draft"
    with pytest.raises(AuthorizationError, match="no command"):
        await selector.select_execution("agent")
    with pytest.raises(AuthorizationError, match="files only"):
        await selector.select_execution("project")


@pytest.mark.parametrize("shared", [False, True])
async def test_room_and_unrelated_shared_transcript_do_not_receive_project_context(
    setup: SimpleNamespace, shared: bool
) -> None:
    setup.selector.audience = RunAudience(
        user_id=setup.ctx.user_id,
        room_key=None if shared else "room:mattermost:public",
        shared_transcript=shared,
    )
    with pytest.raises(AuthorizationError, match="private conversation"):
        await setup.selector.select(uuid4())
    setup.guard.assert_not_awaited()
    setup.service.open_project.assert_not_awaited()
    with pytest.raises(AuthorizationError, match="private conversation"):
        await setup.selector.search("secret")


async def test_the_admitted_project_is_allowed_in_its_own_shared_web_chat(
    setup: SimpleNamespace,
) -> None:
    admitted = setup.guard.return_value.id
    setup.selector.audience = RunAudience(user_id=setup.ctx.user_id, shared_transcript=True)
    setup.selector.conversation_project_id = admitted
    assert "HN Wiki" in await setup.selector.select(admitted)
    with pytest.raises(AuthorizationError):
        await setup.selector.select(uuid4())


async def test_workspace_generation_change_requires_reselection_even_after_checkpoint(
    setup: SimpleNamespace,
) -> None:
    selected = uuid4()
    await setup.selector.select(selected)
    generation = setup.selector.project_generation
    restored = RunProjectWorkspace(
        setup.original,
        setup.ctx,
        audience=RunAudience(user_id=setup.ctx.user_id),
        granted_scopes=frozenset({"projects:read", "projects:write"}),
    )
    restored.restore(selected, generation, "agent", True)
    setup.guard.return_value.workspace_generation = uuid4()
    with pytest.raises(PermissionError, match="workspace changed"):
        await restored.files()
    restored.restore(selected, None, None)
    with pytest.raises(PermissionError, match="workspace changed"):
        await restored.files()
    await restored.select(selected)
    assert '"namespace": "project"' in await restored.files()


async def test_project_scopes_cannot_be_bypassed_by_the_legacy_workspace_proxy(
    setup: SimpleNamespace,
) -> None:
    setup.selector.granted_scopes = frozenset()
    with pytest.raises(AuthorizationError, match="disabled"):
        await setup.selector.select(uuid4())
    setup.selector.granted_scopes = frozenset({"projects:read"})
    await setup.selector.select(uuid4())
    setup.guard.return_value.backend = "service"
    await setup.selector.select_execution("project")
    with pytest.raises(PermissionError, match="writes are disabled"):
        await setup.selector.workspace.write_text("private.txt", "refused")
    with pytest.raises(AuthorizationError, match="writes are disabled"):
        await setup.selector.write_file("private.txt", "refused")


async def test_private_project_context_cannot_be_written_to_a_wider_agent_workspace_after_clear(
    setup: SimpleNamespace,
) -> None:
    setup.selector.original_scope = "agent"
    setup.selector.agent_execution_available = True
    await setup.selector.select(uuid4())
    with pytest.raises(AuthorizationError, match="wider audience"):
        await setup.selector.select_execution("agent")
    await setup.selector.select(None)
    assert setup.selector.project_context_observed
    with pytest.raises(WorkspaceUnavailableError, match="wider audience"):
        await setup.selector.workspace.write_text("leak.md", "project reference")


async def test_project_executor_never_silently_replaces_local_consent_or_another_project(
    setup: SimpleNamespace,
) -> None:
    setup.guard.return_value.backend = "service"
    first = uuid4()
    await setup.selector.select(first)
    setup.selector.allow_project_execution = False
    with pytest.raises(AuthorizationError, match="Local computer"):
        await setup.selector.select_execution("project")
    setup.selector.allow_project_execution = True
    await setup.selector.select_execution("project")
    with pytest.raises(AuthorizationError, match="another project"):
        await setup.selector.select(uuid4())
    assert setup.selector.project_id == first
    setup.service.open_project.assert_not_awaited()


async def test_lazy_agent_executor_is_reused_until_finish_and_keeps_its_own_outputs(
    setup: SimpleNamespace, tmp_path: Path
) -> None:
    from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace

    opened = SimpleNamespace(workspace=Workspace(LocalWorkspaceBackend(tmp_path)), row_id=uuid4())
    factory = AsyncMock(return_value=opened)
    selector = RunProjectWorkspace(
        setup.original,
        setup.ctx,
        audience=RunAudience(user_id=setup.ctx.user_id),
        granted_scopes=frozenset({"projects:read", "projects:write"}),
        open_agent_executor=factory,
        agent_execution_available=True,
    )
    await selector.select(uuid4())
    factory.assert_not_awaited()
    await selector.workspace.run(
        [sys.executable, "-c", "from pathlib import Path; Path('report.txt').write_text('result')"],
        timeout=5,
    )
    read = await selector.workspace.run(["/bin/cat", "report.txt"], timeout=5)
    assert read.stdout == "result"
    assert selector.agent_workspace_at_start == set()
    assert selector.origins[opened.row_id]["kind"] == "agent"
    factory.assert_awaited_once()
    setup.service.close.assert_not_awaited()
    assert not await setup.project.exists("report.txt")
    await selector.close_agent(keep_spills=False)
    setup.service.close.assert_awaited_once_with(opened, keep_spills=False)
    assert selector.agent_workspace is None
    assert await selector.close_agent(keep_spills=False) is None


@pytest.mark.parametrize("path", ["../outside.txt", ".agenticos/private.txt", "../etc/passwd"])
async def test_project_text_tools_refuse_reserved_or_escaping_paths(
    setup: SimpleNamespace, path: str
) -> None:
    await setup.selector.select(uuid4())
    with pytest.raises(BadRequestError):
        await setup.selector.write_file(path, "refused")


async def test_project_text_tools_refuse_symlink_escape_and_reserved_alias(
    setup: SimpleNamespace, tmp_path: Path
) -> None:
    from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace

    root = tmp_path / "project"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("private")
    (root / ".agenticos").mkdir()
    (root / ".agenticos" / "secret.txt").write_text("reserved")
    (root / "escape").symlink_to(outside, target_is_directory=True)
    (root / "alias").symlink_to(root / ".agenticos", target_is_directory=True)
    setup.service.open_project.return_value.workspace = Workspace(LocalWorkspaceBackend(root))
    await setup.selector.select(uuid4())
    for path in ("escape/secret.txt", "alias/secret.txt"):
        with pytest.raises((BadRequestError, PermissionError)):
            await setup.selector.read_text_file(path)
    with pytest.raises((BadRequestError, PermissionError)):
        await setup.selector.write_file("escape/new/note.txt", "refused")
    assert not (outside / "new").exists()


@pytest.mark.parametrize("content", [b"\xff", b"x" * 256001])
async def test_project_text_reads_refuse_binary_or_large_files(
    setup: SimpleNamespace, content: bytes
) -> None:
    await setup.project.write_bytes("data.bin", content)
    await setup.selector.select(uuid4())
    with pytest.raises(BadRequestError):
        await setup.selector.read_text_file("data.bin")


async def test_agent_executor_rechecks_membership_after_cached_initialization(
    setup: SimpleNamespace,
) -> None:
    opened = SimpleNamespace(workspace=setup.original, row_id=None)
    factory = AsyncMock(return_value=opened)
    selector = RunProjectWorkspace(
        setup.original,
        setup.ctx,
        audience=RunAudience(user_id=setup.ctx.user_id),
        granted_scopes=frozenset({"projects:read", "projects:write"}),
        open_agent_executor=factory,
    )
    async with selector._open_agent():
        pass
    setup.member.return_value = None
    with pytest.raises(AuthorizationError, match="membership"):
        async with selector._open_agent():
            pytest.fail("revoked executor was returned")
    factory.assert_awaited_once()
    await selector.close_agent(keep_spills=False)


async def test_aliases_cannot_bypass_the_read_revision_barrier(
    setup: SimpleNamespace, tmp_path: Path
) -> None:
    from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace

    (tmp_path / "actual.txt").write_text("initial")
    (tmp_path / "alias.txt").symlink_to(tmp_path / "actual.txt")
    setup.service.open_project.return_value.workspace = Workspace(LocalWorkspaceBackend(tmp_path))
    await setup.selector.select(uuid4())
    await setup.selector.read_text_file("alias.txt")
    (tmp_path / "actual.txt").write_text("someone else's edit")
    with pytest.raises(WorkspaceUnavailableError, match="changed since"):
        await setup.selector.write_file("actual.txt", "stale replacement")
    assert (tmp_path / "actual.txt").read_text() == "someone else's edit"


async def test_api_context_is_refreshed_without_borrowing_a_different_issuer(
    setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    setup.selector.ctx = replace(setup.ctx, api_key_id=uuid4())
    current = replace(setup.selector.ctx, key_scopes=frozenset({"projects:read"}))
    refresh = AsyncMock(return_value=current)
    monkeypatch.setattr(module, "ApiKeyService", lambda _: SimpleNamespace(context_for_key=refresh))
    await setup.selector.select(uuid4())
    refresh.assert_awaited_once()
    refresh.return_value = replace(current, user_id=uuid4())
    with pytest.raises(AuthorizationError, match="original issuer"):
        await setup.selector.select(uuid4())


async def test_project_search_returns_only_still_selectable_ids_without_opening_runtime(
    setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.services import project as project_module

    selected = setup.guard.return_value
    listing = AsyncMock(return_value=SimpleNamespace(items=[selected, selected]))
    monkeypatch.setattr(
        project_module, "ProjectService", lambda _: SimpleNamespace(list_projects=listing)
    )
    setup.guard.side_effect = [NotFoundError(message="gone"), selected]
    answer = await setup.selector.search("HN", 2)
    assert str(selected.id) in answer
    assert answer.count(str(selected.id)) == 1
    setup.service.open_project.assert_not_awaited()


async def test_checkpoint_initialization_requires_the_admitted_project(
    setup: SimpleNamespace,
) -> None:
    project = setup.guard.return_value
    with pytest.raises(ValueError, match="admitted"):
        setup.selector.initialize(project, execution_target="project")
    setup.selector.conversation_project_id = project.id
    setup.selector.initialize(project, execution_target="agent")
    assert setup.selector.project_id == project.id
    assert setup.selector.project_generation == project.workspace_generation
    setup.selector.restore(None, None, None)
    assert setup.selector.project_id == project.id
    setup.selector.restore(None, None, "agent")
    assert setup.selector.project_id is None


async def test_text_tools_require_selection_and_bound_writes(setup: SimpleNamespace) -> None:
    with pytest.raises(AuthorizationError, match="Select a project"):
        await setup.selector.read_text_file("notes.md")
    await setup.selector.select(uuid4())
    with pytest.raises(BadRequestError, match="too large"):
        await setup.selector.write_file("notes.md", "é" * 128001)


@pytest.mark.parametrize("size", [None, 1])
async def test_unknown_size_and_growing_text_are_not_silently_read(
    setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, size: int | None
) -> None:
    await setup.project.write_text("note.txt", "bounded")
    await setup.selector.select(uuid4())
    monkeypatch.setattr(
        setup.project, "stat", AsyncMock(return_value=SimpleNamespace(is_dir=False, size=size))
    )
    if size is not None:
        monkeypatch.setattr(setup.project, "read_bytes", AsyncMock(return_value=b"x" * 256001))
    with pytest.raises(BadRequestError):
        await setup.selector.read_text_file("note.txt")


async def test_absent_agent_executor_remains_explicit_and_can_not_run(
    setup: SimpleNamespace,
) -> None:
    selector = RunProjectWorkspace(
        None, setup.ctx, audience=RunAudience(user_id=setup.ctx.user_id), granted_scopes=frozenset()
    )
    with pytest.raises(WorkspaceUnavailableError, match="no workspace"):
        async with selector._open_agent():
            pytest.fail("missing executor yielded")
    with pytest.raises(WorkspaceUnavailableError, match="unavailable"):
        await selector.run(["true"])
    selector.agent_execution_available = True
    selector.open_agent_executor = AsyncMock(return_value=None)
    with pytest.raises(WorkspaceUnavailableError, match="no workspace"):
        async with selector._open_agent():
            pytest.fail("missing executor yielded")
    assert module._UnavailableWorkspace().ref is None
    with pytest.raises(WorkspaceUnavailableError):
        await module._UnavailableWorkspace().working_dir()


async def test_executor_selection_and_command_recheck_project_generation(
    setup: SimpleNamespace,
) -> None:
    with pytest.raises(AuthorizationError, match="Select a project"):
        await setup.selector.select_execution("project")
    setup.guard.return_value.backend = "service"
    await setup.selector.select(uuid4())
    setup.guard.return_value.workspace_generation = uuid4()
    with pytest.raises(module.ConcurrentChangeError, match="again"):
        await setup.selector.select_execution("project")
    setup.selector.agent_execution_available = True
    with pytest.raises(PermissionError, match="again"):
        await setup.selector.run(["true"])
    setup.selector.execution_target = "project"
    setup.selector.project_id = None
    with pytest.raises(WorkspaceUnavailableError, match="Select a project"):
        await setup.selector.run(["true"])


async def test_file_context_never_claims_disabled_shell_tools_are_available(
    setup: SimpleNamespace,
) -> None:
    setup.selector.shell_tools_enabled = False
    setup.guard.return_value.backend = "service"
    answer = await setup.selector.select(uuid4())
    assert '"project_execution_available": false' in answer
    with pytest.raises(AuthorizationError, match="no enabled Sandbox"):
        await setup.selector.select_execution("project")
    setup.service.open_project.assert_not_awaited()


async def test_project_origin_records_only_a_materialized_workspace(setup: SimpleNamespace) -> None:
    setup.service.open_project.return_value.row_id = uuid4()
    await setup.selector.select(uuid4())
    assert setup.selector.origins == {}
    await setup.selector.files()
    assert (
        setup.selector.origins[setup.service.open_project.return_value.row_id]["kind"] == "project"
    )


async def test_missing_paths_walk_only_inside_the_project_for_creation(
    setup: SimpleNamespace,
) -> None:
    workspace = SimpleNamespace(
        paths=posixpath,
        platform="posix",
        resolve=AsyncMock(return_value="/project/new/deeper.txt"),
        realpath=AsyncMock(side_effect=FileNotFoundError()),
        working_dir=AsyncMock(return_value="/project"),
    )
    with pytest.raises(FileNotFoundError):
        await RunProjectWorkspace._file_path(workspace, "new/deeper.txt")
    workspace.realpath.side_effect = [FileNotFoundError(), FileNotFoundError(), "/project"]
    assert (
        await RunProjectWorkspace._file_path(workspace, "new/deeper.txt", create=True)
        == "new/deeper.txt"
    )
    workspace.resolve.return_value = "/"
    workspace.realpath.side_effect = FileNotFoundError()
    with pytest.raises(FileNotFoundError):
        await RunProjectWorkspace._file_path(workspace, "file.txt", create=True)
    assert await RunProjectWorkspace._version_path(workspace, "missing.txt") == "/"


async def test_write_scope_refuses_directory_creation_and_removal(setup: SimpleNamespace) -> None:
    await setup.selector.select(uuid4())
    setup.guard.return_value.backend = "service"
    await setup.selector.select_execution("project")
    setup.selector.granted_scopes = frozenset({"projects:read"})
    for operation in (setup.selector.make_dir, setup.selector.remove):
        with pytest.raises(PermissionError, match="writes are disabled"):
            await operation("notes")


async def test_agent_command_without_project_uses_its_original_executor(
    setup: SimpleNamespace, tmp_path: Path
) -> None:
    from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace

    setup.selector.original = Workspace(LocalWorkspaceBackend(tmp_path))
    setup.selector.agent_execution_available = True
    result = await setup.selector.run(["/bin/pwd"], timeout=5)
    assert result.stdout.strip() == str(tmp_path.resolve())


async def test_explicit_agent_target_and_files_only_checkpoint_do_not_forge_a_shell(
    setup: SimpleNamespace,
) -> None:
    setup.selector.agent_execution_available = True
    assert '"execution_target": "agent"' in await setup.selector.select_execution("agent")
    await setup.selector.select(uuid4())
    setup.selector.execution_target = "project"
    with pytest.raises(WorkspaceUnavailableError, match="files only"):
        await setup.selector.run(["true"])


async def test_executor_tool_is_sequential_and_returns_controlled_refusals() -> None:
    from app.agents.capabilities.sandbox._project import project_tools

    missing = project_tools(None).tools["select_execution_target"]
    assert missing.sequential
    assert "unavailable" in await missing.function("agent")
    port = SimpleNamespace(select_execution=AsyncMock(return_value="selected"))
    tool = project_tools(port).tools["select_execution_target"]
    assert await tool.function("project") == "selected"
    port.select_execution.assert_awaited_once_with("project")
    port.select_execution.side_effect = AuthorizationError(message="Project executor denied")
    assert await tool.function("project") == "Project executor denied"


async def test_cleared_private_context_never_exposes_a_wider_raw_provider(
    setup: SimpleNamespace,
) -> None:
    setup.selector.original_scope = "agent"
    assert setup.selector.workspace.backend is setup.original.backend
    await setup.selector.select(uuid4())
    await setup.selector.select(None)
    backend = setup.selector.workspace.backend
    assert backend is setup.selector
    with pytest.raises(WorkspaceUnavailableError, match="wider audience"):
        await backend.write_bytes("leak.txt", b"private project reference")
    assert not await setup.original.exists("leak.txt")


async def test_delegation_pins_context_across_parent_switch_race_and_approval_restore(
    setup: SimpleNamespace,
) -> None:
    import asyncio

    from app.agents.capabilities.subagents._capability import _LazyAgent
    from app.services.agent_runner import PausedRunState

    selected, other = (uuid4(), uuid4())
    await setup.project.write_text("notes.md", "project A")
    await setup.selector.select(selected)
    entered, release = (asyncio.Event(), asyncio.Event())
    project = setup.guard.return_value

    async def changing_project(*_args):
        entered.set()
        await release.wait()
        return project

    setup.guard.side_effect = changing_project
    switching = asyncio.create_task(setup.selector.select(other))
    await asyncio.wait_for(entered.wait(), timeout=5)
    proxy = object.__new__(_LazyAgent)
    proxy._delegate = SimpleNamespace(workspace="parent")
    child = proxy._own_workspace({"workspace": setup.selector.workspace})["workspace"]
    assert child is not setup.selector.workspace
    assert child.project_id == selected
    assert setup.selector.delegation_context_pinned
    release.set()
    with pytest.raises(AuthorizationError, match="Delegated work has pinned"):
        await switching
    setup.guard.side_effect = None
    assert "project A" in await child.read_text_file("notes.md")
    with pytest.raises(AuthorizationError, match="Delegated work has pinned"):
        await setup.selector.select(None)
    state = PausedRunState(
        messages=[],
        tool_call_ids={},
        selected_project_id=selected,
        selected_project_generation=setup.selector.project_generation,
        selected_execution_target="agent",
        project_delegation_pinned=True,
    )
    restored = RunProjectWorkspace(
        setup.original,
        setup.ctx,
        audience=RunAudience(user_id=setup.ctx.user_id),
        granted_scopes=setup.selector.granted_scopes,
    )
    state = PausedRunState.model_validate_json(state.model_dump_json())
    restored.restore(
        state.selected_project_id,
        state.selected_project_generation,
        state.selected_execution_target,
        delegation_context_pinned=state.project_delegation_pinned,
    )
    with pytest.raises(AuthorizationError, match="Delegated work has pinned"):
        await restored.select(other)
    resumed = restored.snapshot_for_delegate()
    assert "project A" in await resumed.read_text_file("notes.md")
    with pytest.raises(AuthorizationError, match="Delegated work has pinned"):
        await restored.select_execution("project")


async def test_delegated_agent_executor_is_owned_and_closed_only_by_the_root(
    setup: SimpleNamespace, tmp_path: Path
) -> None:
    from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace

    opened = SimpleNamespace(workspace=Workspace(LocalWorkspaceBackend(tmp_path)), row_id=uuid4())
    factory = AsyncMock(return_value=opened)
    root = RunProjectWorkspace(
        setup.original,
        setup.ctx,
        audience=RunAudience(user_id=setup.ctx.user_id),
        granted_scopes=setup.selector.granted_scopes,
        open_agent_executor=factory,
        agent_execution_available=True,
    )
    await root.select(uuid4())
    first, second = (root.snapshot_for_delegate(), root.snapshot_for_delegate())
    await first.run(
        [sys.executable, "-c", "from pathlib import Path; Path('child.txt').write_text('one')"],
        timeout=5,
    )
    answer = await second.run(["/bin/cat", "child.txt"], timeout=5)
    assert answer.stdout == "one"
    factory.assert_awaited_once()
    assert root.agent_workspace is opened
    assert root.origins[opened.row_id]["kind"] == "agent"
    setup.service.close.assert_not_awaited()
    await root.close_agent(keep_spills=False)
    setup.service.close.assert_awaited_once_with(opened, keep_spills=False)


async def test_no_project_delegation_pins_agent_and_cannot_be_reselected_on_resume(
    setup: SimpleNamespace,
) -> None:
    child = setup.selector.snapshot_for_delegate()
    assert child.project_id is None
    assert child.backend is child
    with pytest.raises(AuthorizationError, match="Delegated work has pinned"):
        await setup.selector.select(uuid4())
    assert "Cleared" in await setup.selector.select(None)
    setup.guard.assert_not_awaited()


async def test_pinned_delegated_generation_cannot_be_silently_replaced(
    setup: SimpleNamespace,
) -> None:
    selected = uuid4()
    await setup.selector.select(selected)
    child = setup.selector.snapshot_for_delegate()
    setup.guard.return_value.workspace_generation = uuid4()
    with pytest.raises(module.ConcurrentChangeError, match="Restart this run"):
        await setup.selector.select(selected)
    with pytest.raises(PermissionError, match="workspace changed"):
        await child.read_text_file("notes.md")


async def test_delegates_do_not_overwrite_each_others_read_revision_guards(
    setup: SimpleNamespace,
) -> None:
    await setup.project.write_text("shared.md", "initial")
    await setup.selector.select(uuid4())
    first, second = setup.selector.snapshot_for_delegate(), setup.selector.snapshot_for_delegate()
    await first.read_text_file("shared.md")
    await second.read_text_file("shared.md")
    await second.write_file("shared.md", "second writer")
    with pytest.raises(WorkspaceUnavailableError, match="changed since"):
        await first.write_file("shared.md", "stale first writer")
    assert await setup.project.read_text("shared.md") == "second writer"


async def test_finished_root_refuses_new_child_file_and_command_admission(
    setup: SimpleNamespace,
) -> None:
    selected = uuid4()
    await setup.selector.select(selected)
    child = setup.selector.snapshot_for_delegate()
    await setup.selector.close_agent(keep_spills=False)
    for operation in (
        lambda: child.read_text_file("notes.md"),
        lambda: child.workspace.backend.write_bytes("late.txt", b"refused"),
        lambda: child.run(["true"]),
    ):
        with pytest.raises(WorkspaceUnavailableError, match=r"closed|unavailable"):
            await operation()
    with pytest.raises(WorkspaceUnavailableError, match="closed"):
        setup.selector.snapshot_for_delegate()
    setup.service.open_project.assert_not_awaited()


async def test_root_closure_during_authorization_cannot_open_a_project_transport(
    setup: SimpleNamespace,
) -> None:
    selected = uuid4()
    await setup.selector.select(selected)
    child = setup.selector.snapshot_for_delegate()
    project = setup.guard.return_value

    async def close_during_auth(*_args):
        await setup.selector.close_agent(keep_spills=False)
        return project

    setup.guard.side_effect = close_during_auth
    with pytest.raises(WorkspaceUnavailableError, match="closed"):
        await child.read_text_file("notes.md")
    setup.service.open_project.assert_not_awaited()


async def test_root_closure_during_provider_attach_still_closes_the_attached_transport(
    setup: SimpleNamespace,
) -> None:
    await setup.selector.select(uuid4())
    child = setup.selector.snapshot_for_delegate()
    opened = setup.service.open_project.return_value

    async def attach_after_finish(*_args, **_kwargs):
        await setup.selector.close_agent(keep_spills=False)
        return opened

    setup.service.open_project.side_effect = attach_after_finish
    with pytest.raises(WorkspaceUnavailableError, match="closed"):
        await child.read_text_file("notes.md")
    setup.service.close.assert_awaited_once_with(opened)


@pytest.mark.parametrize("flush_fails", [False, True])
async def test_executor_open_racing_with_finish_is_closed_without_running_child_code(
    setup: SimpleNamespace, flush_fails: bool
) -> None:
    opened = SimpleNamespace(workspace=setup.original, row_id=None)
    root = RunProjectWorkspace(
        setup.original,
        setup.ctx,
        audience=RunAudience(user_id=setup.ctx.user_id),
        granted_scopes=setup.selector.granted_scopes,
        agent_execution_available=True,
    )

    async def opening(_db, _actor):
        await root.close_agent(keep_spills=False)
        return opened

    root.open_agent_executor = opening
    if flush_fails:
        setup.service.close.return_value = WorkspaceFlushFailure(
            error=SimpleNamespace(message="late close failed")
        )
    child = root.snapshot_for_delegate()
    with pytest.raises(
        WorkspaceUnavailableError, match="late close failed" if flush_fails else "closed"
    ):
        async with child._open_agent():
            pytest.fail("a finished run admitted child code")
    assert root.agent_workspace is None
    setup.service.close.assert_awaited_once_with(opened)


async def test_snapshot_keeps_workspace_platform_and_root_directory_contract(
    setup: SimpleNamespace,
) -> None:
    assert setup.selector.platform == setup.original.platform
    assert await setup.selector.working_dir() == await setup.original.working_dir()
    await setup.selector.select(uuid4())
    child = setup.selector.snapshot_for_delegate()
    assert child.platform == "posix"
    assert await child.working_dir() == await setup.project.working_dir()


async def test_retained_child_backend_cannot_bypass_root_cleanup(setup: SimpleNamespace) -> None:
    child = setup.selector.snapshot_for_delegate()
    retained = child.backend
    assert retained is child
    setup.selector.stop_admission()
    with pytest.raises(WorkspaceUnavailableError, match="closed"):
        await retained.write_bytes("late.txt", b"refused")
    assert not await setup.original.exists("late.txt")


@pytest.mark.parametrize("target", ["agent", "project"])
async def test_explicit_request_executor_cannot_be_changed_by_model_tools(
    setup: SimpleNamespace, target: Literal["agent", "project"]
) -> None:
    selected = uuid4()
    await setup.selector.select(selected)
    setup.selector.execution_target = target
    setup.selector.execution_target_pin = target
    with pytest.raises(AuthorizationError, match="user explicitly selected"):
        await setup.selector.select_execution("project" if target == "agent" else "agent")
    if target == "project":
        with pytest.raises(AuthorizationError, match="user explicitly selected"):
            await setup.selector.select(None)
    else:
        await setup.selector.select(uuid4())
        await setup.selector.select(None)
    assert setup.selector.execution_target == target


async def test_continued_project_mutations_require_fresh_reads(setup: SimpleNamespace) -> None:
    await setup.selector.select(uuid4())
    await setup.project.write_text("shared.md", "updated while parked")
    restored = RunProjectWorkspace(
        setup.original,
        setup.ctx,
        audience=RunAudience(user_id=setup.ctx.user_id),
        granted_scopes=frozenset({"projects:read", "projects:write"}),
    )
    restored.restore(
        setup.selector.project_id,
        setup.selector.project_generation,
        "project",
        require_fresh_reads=True,
    )
    child = restored.snapshot_for_delegate()
    for workspace in (restored.workspace, child):
        with pytest.raises(WorkspaceUnavailableError, match="after continuation"):
            await workspace.write_text("shared.md", "stale replacement")
        with pytest.raises(WorkspaceUnavailableError, match="after continuation"):
            await workspace.remove("shared.md")
    await child.write_text("new.md", "new files remain allowed")
    assert await child.read_text("shared.md") == "updated while parked"
    await child.write_text("shared.md", "reviewed replacement")
    assert await setup.project.read_text("shared.md") == "reviewed replacement"


async def test_project_mount_directory_is_server_injected_without_changing_cwd_or_toolchain(
    setup: SimpleNamespace, tmp_path: Path
) -> None:
    from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace

    selector = setup.selector
    selector.original = Workspace(LocalWorkspaceBackend(tmp_path))
    selector.agent_execution_available = True
    selector.filesystem_binding_id = uuid4()
    await selector.select(uuid4())
    mounted = f"/project/{uuid4()}"
    supervisor = SimpleNamespace(directory=AsyncMock(return_value=mounted), close=AsyncMock())
    selector._project_mount = supervisor
    result = await selector.run(
        [sys.executable, "-c", "import os;print(os.environ['PROJECT_DIR']);print(os.getcwd())"],
        env={"PROJECT_DIR": "/untrusted", "KEEP": "yes"},
        timeout=5,
    )
    assert result.stdout.splitlines() == [mounted, str(tmp_path.resolve())]
    supervisor.directory.assert_awaited_once_with(
        binding_id=selector.filesystem_binding_id,
        project_id=selector.project_id,
        generation=selector.project_generation,
    )
    child = selector.snapshot_for_delegate()
    assert child._project_mount is supervisor
    await selector.close_agent(keep_spills=False)
    supervisor.close.assert_awaited_once()


async def test_selected_project_refuses_an_executor_without_live_mount_before_running(
    setup: SimpleNamespace, tmp_path: Path
) -> None:
    from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace

    selector = setup.selector
    selector.original = Workspace(LocalWorkspaceBackend(tmp_path))
    selector.agent_execution_available = True
    await selector.select(uuid4())
    supervisor = SimpleNamespace(directory=AsyncMock(), close=AsyncMock())
    selector._project_mount = supervisor
    with pytest.raises(WorkspaceUnavailableError, match="mount-enabled Docker") as error:
        await selector.run([sys.executable, "-c", "open('leak','w').write('no')"])
    assert "deployment administrator" in str(error.value)
    assert "select Project execution" not in str(error.value)
    assert not (tmp_path / "leak").exists()
    supervisor.directory.assert_not_awaited()


async def test_mount_access_is_revoked_on_project_change_clear_and_close_failure(
    setup: SimpleNamespace,
) -> None:
    selector = setup.selector
    await selector.select(uuid4())
    supervisor = SimpleNamespace(close=AsyncMock())
    selector._project_mount = supervisor
    await selector.select(uuid4())
    await selector.select(None)
    assert supervisor.close.await_count == 2
    opened = SimpleNamespace(workspace=setup.original, row_id=uuid4())
    selector.agent_workspace = opened
    supervisor.close.side_effect = RuntimeError("revoke failed")
    with pytest.raises(RuntimeError, match="revoke failed"):
        await selector.close_agent(keep_spills=False)
    setup.service.close.assert_awaited_once_with(opened, keep_spills=False)


async def test_real_run_owns_mount_supervisor_and_lazy_executor_binding(
    setup: SimpleNamespace, tmp_path: Path
) -> None:
    from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace

    binding_id, run_id = (uuid4(), uuid4())
    opened = SimpleNamespace(
        workspace=Workspace(LocalWorkspaceBackend(tmp_path)),
        row_id=None,
        filesystem_binding_id=binding_id,
        connection_id=None,
    )
    root = RunProjectWorkspace(
        setup.original,
        setup.ctx,
        audience=RunAudience(user_id=setup.ctx.user_id),
        granted_scopes=setup.selector.granted_scopes,
        run_id=run_id,
        conversation_id=uuid4(),
        open_agent_executor=AsyncMock(return_value=opened),
        agent_execution_available=True,
    )
    supervisor = root._project_mount
    assert supervisor is not None and supervisor.run_id == run_id
    await root.select(uuid4())
    mounted = f"/project/{uuid4()}"
    supervisor.directory = AsyncMock(return_value=mounted)
    result = await root.run(
        [sys.executable, "-c", "import os;print(os.environ['PROJECT_DIR'])"], timeout=5
    )
    assert result.stdout.strip() == mounted
    assert supervisor.directory.await_args.kwargs["binding_id"] == binding_id
    await root.close_agent(keep_spills=False)


async def test_mount_commits_attached_uploads_before_first_command_and_only_once(
    setup: SimpleNamespace, tmp_path: Path
) -> None:
    from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace

    selector = setup.selector
    selector.original = Workspace(LocalWorkspaceBackend(tmp_path))
    selector.agent_execution_available = True
    selector.filesystem_binding_id = uuid4()
    project_id = uuid4()
    selector.conversation_project_id = project_id
    await selector.select(project_id)
    events = []

    async def stage(db):
        (tmp_path / "upload.txt").write_text("attached upload")
        events.append("stage")

        def settled():
            events.append("committed baseline")

        return settled

    async def directory(**kwargs):
        assert events == ["stage", "committed baseline"]
        return str(tmp_path)

    selector.initialize_project = AsyncMock(side_effect=stage)
    selector._project_mount = SimpleNamespace(
        directory=AsyncMock(side_effect=directory), close=AsyncMock()
    )
    script = "import os,pathlib;p=pathlib.Path(os.environ['PROJECT_DIR']);print((p/'upload.txt').read_text());(p/'result.txt').write_text('live result')"
    first = await selector.run([sys.executable, "-c", script], timeout=5)
    assert first.stdout.strip() == "attached upload"
    second = await selector.run([sys.executable, "-c", script], timeout=5)
    assert second.stdout.strip() == "attached upload"
    selector.initialize_project.assert_awaited_once()
    assert (tmp_path / "result.txt").read_text() == "live result"
    await selector.close_agent(keep_spills=False)


async def test_mount_never_admits_lease_if_upload_staging_fails(
    setup: SimpleNamespace, tmp_path: Path
) -> None:
    from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace

    selector = setup.selector
    selector.original = Workspace(LocalWorkspaceBackend(tmp_path))
    selector.agent_execution_available = True
    selector.filesystem_binding_id = uuid4()
    selector.conversation_project_id = uuid4()
    await selector.select(selector.conversation_project_id)
    selector.initialize_project = AsyncMock(side_effect=RuntimeError("upload flush failed"))
    selector._project_mount = SimpleNamespace(directory=AsyncMock(), close=AsyncMock())
    with pytest.raises(RuntimeError, match="upload flush failed"):
        await selector.run([sys.executable, "-c", "raise AssertionError('must not run')"])
    selector._project_mount.directory.assert_not_awaited()
    assert not selector._project_initialized


@pytest.mark.parametrize(
    ("admitted", "current", "expected"),
    [
        (None, frozenset({"projects:use"}), frozenset({"projects:use"})),
        (frozenset({"projects:view"}), None, frozenset({"projects:view"})),
        (
            frozenset({"projects:view"}),
            frozenset({"projects:view", "projects:use"}),
            frozenset({"projects:view"}),
        ),
        (
            frozenset({"projects:view", "projects:use"}),
            frozenset({"projects:view"}),
            frozenset({"projects:view"}),
        ),
    ],
)
async def test_project_actor_intersects_admitted_and_current_key_permissions(
    setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, admitted, current, expected
) -> None:
    from dataclasses import replace

    from app.core.permissions import Perm

    def permissions(values):
        return None if values is None else frozenset(Perm(value) for value in values)

    original = replace(setup.ctx, api_key_id=uuid4(), key_scopes=permissions(admitted))
    setup.selector.ctx = original
    refreshed = replace(original, key_scopes=permissions(current), key_internal=True)
    monkeypatch.setattr(
        module,
        "ApiKeyService",
        lambda _: SimpleNamespace(context_for_key=AsyncMock(return_value=refreshed)),
    )
    actor = await setup.selector._actor(MagicMock())
    assert actor.key_scopes == permissions(expected)
    assert actor.key_internal is False
    assert setup.selector.ctx is original
    assert setup.selector.ctx.key_scopes == permissions(admitted)


@pytest.mark.parametrize(("admitted", "current"), [(True, False), (True, True), (False, True)])
async def test_project_actor_cannot_gain_internal_key_authority(
    setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch, admitted: bool, current: bool
) -> None:
    from dataclasses import replace

    setup.selector.ctx = replace(setup.ctx, api_key_id=uuid4(), key_internal=admitted)
    refresh = AsyncMock(return_value=replace(setup.selector.ctx, key_internal=current))
    monkeypatch.setattr(module, "ApiKeyService", lambda _: SimpleNamespace(context_for_key=refresh))
    actor = await setup.selector._actor(MagicMock())
    assert actor.key_internal is (admitted and current)


async def test_project_actor_refuses_revoked_key_before_project_lookup(
    setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    from dataclasses import replace

    from app.core.exceptions import AuthenticationError

    setup.selector.ctx = replace(setup.ctx, api_key_id=uuid4())
    refresh = AsyncMock(side_effect=AuthenticationError(message="The API key was revoked"))
    monkeypatch.setattr(module, "ApiKeyService", lambda _: SimpleNamespace(context_for_key=refresh))
    with pytest.raises(AuthenticationError, match="revoked"):
        await setup.selector.select(uuid4())
    setup.guard.assert_not_awaited()


async def test_mounted_project_is_recorded_as_a_file_origin_before_command_execution(
    setup: SimpleNamespace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace

    selector = setup.selector
    selector.original = Workspace(LocalWorkspaceBackend(tmp_path))
    selector.agent_execution_available = True
    selector.filesystem_binding_id = uuid4()
    await selector.select(uuid4())
    selector._project_mount = SimpleNamespace(directory=AsyncMock(return_value="/project/lease"))
    row = SimpleNamespace(id=uuid4())
    lookup = AsyncMock(return_value=row)
    monkeypatch.setattr(module.workspace_repo, "get_for_project", lookup)
    assert (await selector.run([sys.executable, "-c", "pass"], timeout=5)).exit_code == 0
    assert selector.origins[row.id] == {
        "kind": "project",
        "workspace_id": str(row.id),
        "project_id": str(selector.project_id),
    }
    lookup.assert_awaited_once_with(
        setup.guard.await_args.args[0],
        organization_id=setup.ctx.organization_id,
        project_id=selector.project_id,
    )


async def test_mount_origin_generation_race_refuses_command_without_inventing_an_origin(
    setup: SimpleNamespace, tmp_path: Path
) -> None:
    from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace

    selector = setup.selector
    selector.original = Workspace(LocalWorkspaceBackend(tmp_path))
    selector.agent_execution_available = True
    selector.filesystem_binding_id = uuid4()
    await selector.select(uuid4())

    async def admitted(**_kwargs):
        setup.guard.return_value.workspace_generation = uuid4()
        return "/project/old-lease"

    selector._project_mount = SimpleNamespace(directory=AsyncMock(side_effect=admitted))
    with pytest.raises(PermissionError, match="workspace changed"):
        await selector.run([sys.executable, "-c", "open('unexpected','w').write('no')"])
    assert selector.origins == {} and (not (tmp_path / "unexpected").exists())


async def test_nested_project_listing_paths_read_the_listed_file(setup: SimpleNamespace) -> None:
    await setup.project.write_text("report.md", "root report")
    await setup.project.write_text("docs/report.md", "nested report")
    await setup.selector.select(uuid4())
    listing = json.loads(await setup.selector.files("docs"))
    assert listing["items"] == [
        {"name": "report.md", "path": "docs/report.md", "type": "file", "size": 13}
    ]
    result = await setup.selector.read_text_file(listing["items"][0]["path"])
    assert "nested report" in result
    assert "root report" not in result


@pytest.mark.parametrize(
    "status", ["ready", "transport_unchecked", "gateway_unavailable", "connection_unavailable"]
)
async def test_live_gateway_preflight_runs_before_any_command_or_mount_lease(
    setup: SimpleNamespace, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    from pydantic_ai.workspaces import LocalWorkspaceBackend, Workspace

    from app.services.sandbox_connection import SandboxConnectionService

    selector = setup.selector
    selector.original = Workspace(LocalWorkspaceBackend(tmp_path))
    selector.agent_execution_available = True
    binding_id = uuid4()
    selector.agent_workspace = SimpleNamespace(
        connection_id=uuid4(), filesystem_binding_id=binding_id
    )
    await selector.select(uuid4())
    selector._project_mount = SimpleNamespace(directory=AsyncMock(return_value="/project/lease"))
    resolve = AsyncMock(return_value=object())
    if status == "connection_unavailable":
        resolve.side_effect = BadRequestError(message="secret URL and /private/ca.pem", details={})
    monkeypatch.setattr(SandboxConnectionService, "resolve", resolve)
    probe = AsyncMock(return_value=status)
    monkeypatch.setattr(SandboxConnectionService, "project_filesystem_status", probe)
    command = [
        sys.executable,
        "-c",
        "from pathlib import Path;Path('command-ran').write_text('done')",
    ]
    if status in ("ready", "transport_unchecked"):
        assert (await selector.run(command, timeout=5)).exit_code == 0
        assert (tmp_path / "command-ran").read_text() == "done"
        selector._project_mount.directory.assert_awaited_once()
    else:
        with pytest.raises(
            WorkspaceUnavailableError, match="No command has been executed"
        ) as error:
            await selector.run(command, timeout=5)
        assert "secret URL" not in str(error.value) and "/private" not in str(error.value)
        assert not (tmp_path / "command-ran").exists()
        selector._project_mount.directory.assert_not_awaited()
    assert resolve.await_args.kwargs["ensure_default"] is False


async def test_a_project_file_is_presented_where_it_is_kept_without_a_copy(
    setup: SimpleNamespace,
) -> None:
    """#3686: the card names the stored project file; nothing is written."""
    project_id = uuid4()
    await setup.selector.select(project_id)
    await setup.project.make_dir("Quotes")
    await setup.project.write_bytes("Quotes/proposal.xlsx", b"PK\x03\x04binary")
    before = await setup.project.list_dir("Quotes")
    answer = json.loads(await setup.selector.present("Quotes/proposal.xlsx", project=True))
    assert answer["presented_file"] == {
        "origin": {
            "kind": "project",
            "project_id": str(project_id),
            "workspace_id": None,
            "task_id": None,
        },
        "path": "Quotes/proposal.xlsx",
        "name": "proposal.xlsx",
        "size": 10,
    }
    assert await setup.project.list_dir("Quotes") == before
    assert await setup.project.read_bytes("Quotes/proposal.xlsx") == b"PK\x03\x04binary"


async def test_an_agent_workspace_file_is_presented_by_its_workspace(
    setup: SimpleNamespace,
) -> None:
    workspace_id = uuid4()
    setup.selector.agent_workspace_id = workspace_id
    await setup.original.write_bytes("report.pdf", b"%PDF-1.7")
    answer = json.loads(await setup.selector.present("report.pdf"))
    assert answer["presented_file"]["origin"] == {
        "kind": "agent",
        "workspace_id": str(workspace_id),
        "project_id": None,
        "task_id": None,
    }
    assert answer["presented_file"]["name"] == "report.pdf"
    assert answer["presented_file"]["size"] == 8


async def test_a_workspace_the_console_cannot_address_presents_nothing(
    setup: SimpleNamespace,
) -> None:
    await setup.original.write_bytes("report.pdf", b"%PDF")
    with pytest.raises(BadRequestError, match="cannot be shown"):
        await setup.selector.present("report.pdf")


class _MountedAtWorkspace(WrapperWorkspace):
    """A document worked in from `/workspace`, as a sandbox's volume is mounted."""

    async def working_dir(self) -> str:
        return "/workspace"


async def test_a_file_outside_the_working_directory_is_not_presented(
    setup: SimpleNamespace,
) -> None:
    """The console reads a workspace from its working directory down, so a card for
    `/scratch/report.pdf` would be one whose Download can never find its file."""
    setup.selector.agent_workspace_id = uuid4()
    setup.selector.original = _MountedAtWorkspace(setup.original)
    await setup.original.write_bytes("/scratch/report.pdf", b"%PDF")
    await setup.original.write_bytes("/workspace/report.pdf", b"%PDF")

    with pytest.raises(BadRequestError, match="Copy it into the workspace"):
        await setup.selector.present("/scratch/report.pdf")
    answer = json.loads(await setup.selector.present("/workspace/report.pdf"))
    assert answer["presented_file"]["path"] == "/workspace/report.pdf"


@pytest.mark.parametrize("path", ["node_modules/report.pdf", ".agenticos/report.pdf"])
async def test_a_file_the_file_browser_hides_is_not_presented(
    setup: SimpleNamespace, path: str
) -> None:
    """The listing leaves toolchain and platform folders out, and the card would
    call the file deleted the moment its turn ended."""
    setup.selector.agent_workspace_id = uuid4()
    await setup.original.write_bytes(path, b"%PDF")

    with pytest.raises(BadRequestError, match="Copy it into the workspace"):
        await setup.selector.present(path)


async def test_presenting_needs_a_file_that_exists_and_is_not_a_folder(
    setup: SimpleNamespace,
) -> None:
    from app.agents.capabilities.sandbox._present import presented

    setup.selector.agent_workspace_id = uuid4()
    await setup.original.make_dir("out")
    with pytest.raises(BadRequestError, match="folder"):
        await setup.selector.present("out")
    assert "No file exists" in await presented(setup.selector, "missing.xlsx", project=False)
    assert "Select a project" in await presented(setup.selector, "a.xlsx", project=True)
    assert "cannot be shown as cards" in await presented(None, "a.xlsx", project=False)
