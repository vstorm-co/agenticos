"""A run is told which shared project files changed since it read them."""

from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic_ai import Agent, Authority
from pydantic_ai.capabilities import AbstractCapability, CombinedCapability
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    UserPromptPart,
    WorkspaceSource,
)
from pydantic_ai.models import ModelRequestContext, ModelRequestParameters
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.workspaces import (
    AuthorityWorkspace,
    FileEntry,
    Workspace,
    WorkspaceError,
    WrapperWorkspace,
)
from pydantic_ai_harness.report_stale_files import StaleFilesPart
from pydantic_ai_harness.report_stale_files._capability import _render

from app.agents.audience import RunAudience
from app.agents.capabilities import sandbox as sandbox_module
from app.agents.capabilities._registry import CapabilityBinding, CapabilityBuildContext
from app.agents.capabilities.sandbox import SandboxConfig
from app.agents.capabilities.sandbox._capability import build_workspace
from app.agents.capabilities.sandbox._project import PROJECT_WORKSPACE_RESOURCE
from app.agents.capabilities.sandbox._stale import (
    STALE_REPORTED_FILES,
    STALE_TRACKED_FILES,
    StaleProjectFiles,
    StaleSharedFiles,
    least_trusted,
)
from app.core.config import Settings
from app.core.exceptions import NotFoundError
from app.core.permissions import AuthContext
from app.services import run_project_workspace as module
from app.services.authz import PrincipalService
from app.services.run_project_workspace import RunProjectWorkspace, _shown, _stale_state
from tests.workspaces import document_workspace

pytestmark = [pytest.mark.anyio, pytest.mark.security]


class Counted(WrapperWorkspace):
    """The project's workspace, counting the operations a check makes on it."""

    def __init__(self, wrapped: Workspace) -> None:
        super().__init__(wrapped)
        self.calls: list[str] = []

    async def realpath(self, path: str) -> str:
        self.calls.append("realpath")
        return await super().realpath(path)

    async def stat(self, path: str) -> FileEntry:
        self.calls.append("stat")
        return await super().stat(path)

    async def read_bytes(self, path: str) -> bytes:
        self.calls.append("read_bytes")
        return await super().read_bytes(path)


@pytest.fixture
def setup(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    db = MagicMock()

    @asynccontextmanager
    async def session() -> AsyncGenerator[MagicMock]:
        yield db

    monkeypatch.setattr(module, "get_db_context", session)
    monkeypatch.setattr(module.workspace_repo, "get_for_project", AsyncMock(return_value=None))
    monkeypatch.setattr(
        PrincipalService,
        "for_member",
        AsyncMock(return_value=SimpleNamespace(role="member", is_app_admin=False, role_perms=None)),
    )
    guard = AsyncMock(
        return_value=SimpleNamespace(
            id=uuid4(),
            name="Wiki",
            backend="state",
            workspace_generation=uuid4(),
            description="",
            instructions="",
            visibility="private",
        )
    )
    monkeypatch.setattr(module, "project_for_workspace", guard)
    project = Counted(document_workspace())
    service = SimpleNamespace(
        open_project=AsyncMock(return_value=SimpleNamespace(workspace=project, row_id=None)),
        close=AsyncMock(return_value=None),
    )
    monkeypatch.setattr(module, "SandboxWorkspaceService", lambda _: service)
    ctx = AuthContext(user_id=uuid4(), organization_id=uuid4(), role="owner")
    selector = RunProjectWorkspace(
        document_workspace(),
        ctx,
        audience=RunAudience(user_id=ctx.user_id),
        granted_scopes=frozenset({"projects:read", "projects:write"}),
    )
    return SimpleNamespace(
        selector=selector, project=project, guard=guard, service=service, ctx=ctx
    )


async def _check(setup: SimpleNamespace) -> tuple[StaleSharedFiles | None, int, list[str]]:
    """What a check reports, how many times it opened the project, and what it did there."""
    opened = setup.service.open_project.await_count
    setup.project.calls.clear()
    stale = await setup.selector.stale_shared_files()
    return stale, setup.service.open_project.await_count - opened, list(setup.project.calls)


class TestOneRun:
    async def test_a_file_another_member_edits_is_named_until_it_is_read_again(
        self, setup: SimpleNamespace
    ) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("notes/plan.md", "first draft")
        await setup.selector.read_file("notes/plan.md")

        await setup.project.write_text("notes/plan.md", "edited by a colleague")
        first, _, _ = await _check(setup)
        second, _, _ = await _check(setup)
        await setup.selector.read_file("notes/plan.md")
        after_reading, _, _ = await _check(setup)

        assert first is not None and first.changed == ("notes/plan.md",)
        assert first.deleted == ()
        assert second == first
        assert after_reading is None

    async def test_the_runs_own_write_is_not_reported(self, setup: SimpleNamespace) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("notes/plan.md", "first draft")
        await setup.selector.read_file("notes/plan.md")

        await setup.selector.write_file("notes/plan.md", "the agent's revision")

        assert (await _check(setup))[0] is None

    async def test_a_deleted_file_is_named_once(self, setup: SimpleNamespace) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("old.md", "to be removed")
        await setup.selector.read_file("old.md")

        await setup.project.remove("old.md")
        first, _, _ = await _check(setup)
        second, _, _ = await _check(setup)

        assert first is not None and first.deleted == ("old.md",) and first.changed == ()
        assert second is None

    async def test_a_file_replaced_by_a_directory_counts_as_deleted(
        self, setup: SimpleNamespace
    ) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("report", "a file")
        await setup.selector.read_file("report")

        await setup.project.remove("report")
        await setup.project.write_text("report/part.md", "now a directory")
        stale, _, _ = await _check(setup)

        assert stale is not None and stale.deleted == ("report",)

    async def test_a_file_written_through_the_project_executor_is_tracked(
        self, setup: SimpleNamespace
    ) -> None:
        await setup.selector.select(uuid4())
        setup.guard.return_value.backend = "service"
        await setup.selector.select_execution("project")
        await setup.selector.workspace.write_text("out.csv", "a,b")
        await setup.selector.workspace.read_text("out.csv")

        await setup.project.write_text("out.csv", "a,b,c")
        stale, _, _ = await _check(setup)

        assert stale is not None and stale.changed == ("out.csv",)

    async def test_a_removal_by_the_run_forgets_the_file(self, setup: SimpleNamespace) -> None:
        await setup.selector.select(uuid4())
        setup.guard.return_value.backend = "service"
        await setup.selector.select_execution("project")
        await setup.selector.workspace.write_text("tmp.md", "scratch")

        await setup.selector.workspace.remove("tmp.md")

        assert (await _check(setup))[0] is None

    async def test_the_label_is_the_path_the_tools_take_and_keeps_its_authority(
        self, setup: SimpleNamespace
    ) -> None:
        setup.service.open_project.return_value = SimpleNamespace(
            workspace=AuthorityWorkspace(
                setup.project, authority="operator", path_authority={"shared": "none"}
            ),
            row_id=None,
        )
        await setup.selector.select(uuid4())
        await setup.project.write_text("shared/a.md", "one")
        await setup.project.write_text("own/b.md", "two")
        await setup.selector.read_file("shared/a.md")
        await setup.selector.read_file("own/b.md")

        await setup.project.write_text("shared/a.md", "changed")
        await setup.project.write_text("own/b.md", "changed")
        stale, _, _ = await _check(setup)

        assert stale is not None
        assert stale.changed == ("own/b.md", "shared/a.md")
        assert {(source.path, source.authority) for source in stale.sources} == {
            ("own/b.md", "operator"),
            ("shared/a.md", "none"),
        }


class TestScope:
    async def test_nothing_tracked_opens_nothing(self, setup: SimpleNamespace) -> None:
        await setup.selector.select(uuid4())

        stale, opens, calls = await _check(setup)

        assert stale is None and opens == 0 and calls == []

    async def test_no_selected_project_opens_nothing(self, setup: SimpleNamespace) -> None:
        assert await _check(setup) == (None, 0, [])

    async def test_one_check_opens_the_project_once_and_reads_each_file_once(
        self, setup: SimpleNamespace
    ) -> None:
        await setup.selector.select(uuid4())
        for name in ("a.md", "b.md", "c.md"):
            await setup.project.write_text(name, name)
            await setup.selector.read_file(name)

        stale, opens, calls = await _check(setup)

        assert stale is None
        assert opens == 1
        assert sorted(calls) == sorted(["realpath", "stat", "read_bytes"] * 3)

    async def test_another_projects_files_are_never_checked(self, setup: SimpleNamespace) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("a.md", "project one")
        await setup.selector.read_file("a.md")
        await setup.selector.select(uuid4())

        await setup.project.write_text("a.md", "changed")

        assert await _check(setup) == (None, 0, [])

    async def test_lost_access_reports_nothing_and_keeps_the_record(
        self, setup: SimpleNamespace
    ) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("a.md", "one")
        await setup.selector.read_file("a.md")
        await setup.project.write_text("a.md", "changed")

        setup.guard.side_effect = NotFoundError(message="Project not found")
        refused, _, calls = await _check(setup)
        setup.guard.side_effect = None
        restored, _, _ = await _check(setup)

        assert refused is None and calls == []
        assert restored is not None and restored.changed == ("a.md",)

    async def test_only_the_most_recent_files_are_tracked(self, setup: SimpleNamespace) -> None:
        await setup.selector.select(uuid4())
        names = [f"f{index}.md" for index in range(STALE_TRACKED_FILES + 1)]
        for name in names:
            await setup.project.write_text(name, "v1")
            await setup.selector.read_file(name)
        for name in names:
            await setup.project.write_text(name, "v2")

        stale, _, _ = await _check(setup)

        assert stale is not None
        assert len(stale.changed) == STALE_TRACKED_FILES
        assert names[0] not in stale.changed
        assert stale.changed[0] == names[-1]

    async def test_files_past_the_byte_budget_wait_for_a_later_check(
        self, setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(module, "STALE_CHECKED_BYTES", 10)
        await setup.selector.select(uuid4())
        await setup.project.write_text("small.md", "1234")
        await setup.project.write_text("large.md", "0123456789abc")
        await setup.selector.read_file("small.md")
        await setup.selector.read_file("large.md")
        await setup.project.write_text("small.md", "5678")
        await setup.project.write_text("large.md", "changed but larger than the budget")

        first, _, _ = await _check(setup)
        monkeypatch.setattr(module, "STALE_CHECKED_BYTES", 1 << 20)
        second, _, _ = await _check(setup)

        assert first is not None and first.changed == ("small.md",)
        assert second is not None and set(second.changed) == {"small.md", "large.md"}

    async def test_reading_a_file_again_makes_it_recent(self, setup: SimpleNamespace) -> None:
        await setup.selector.select(uuid4())
        names = [f"f{index}.md" for index in range(STALE_TRACKED_FILES + 1)]
        await setup.project.write_text(names[0], "v1")
        await setup.selector.read_file(names[0])
        for name in names[1:-1]:
            await setup.project.write_text(name, "v1")
            await setup.selector.read_file(name)
        await setup.selector.read_file(names[0])
        await setup.project.write_text(names[-1], "v1")
        await setup.selector.read_file(names[-1])
        for name in names:
            await setup.project.write_text(name, "v2")

        stale, _, _ = await _check(setup)

        assert stale is not None
        assert names[0] in stale.changed and names[1] not in stale.changed
        assert stale.changed[:2] == (names[-1], names[0])

    async def test_the_byte_budget_is_shared_by_every_file_in_one_check(
        self, setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(module, "STALE_CHECKED_BYTES", 10)
        await setup.selector.select(uuid4())
        for name in ("older.md", "newer.md"):
            await setup.project.write_text(name, "abcdef")
            await setup.selector.read_file(name)
        await setup.project.write_text("older.md", "ghijkl")
        await setup.project.write_text("newer.md", "mnopqr")

        first, _, calls = await _check(setup)
        monkeypatch.setattr(module, "STALE_CHECKED_BYTES", 12)
        second, _, _ = await _check(setup)

        assert first is not None and first.changed == ("newer.md",)
        assert calls.count("read_bytes") == 1
        assert second is not None and second.changed == ("newer.md", "older.md")


class TestAcrossRuns:
    async def test_a_continued_run_starts_with_no_record_and_reports_nothing(
        self, setup: SimpleNamespace
    ) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("a.md", "one")
        await setup.selector.read_file("a.md")
        await setup.project.write_text("a.md", "changed while parked")
        continued = RunProjectWorkspace(
            document_workspace(),
            setup.ctx,
            audience=RunAudience(user_id=setup.ctx.user_id),
            granted_scopes=frozenset({"projects:read", "projects:write"}),
        )
        continued.restore(
            setup.selector.project_id,
            setup.selector.project_generation,
            "project",
            require_fresh_reads=True,
        )
        opened = setup.service.open_project.await_count

        assert await continued.stale_shared_files() is None
        assert setup.service.open_project.await_count == opened

    async def test_a_delegate_starts_from_its_parents_record_and_keeps_its_own(
        self, setup: SimpleNamespace
    ) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("a.md", "one")
        await setup.selector.read_file("a.md")
        delegate = setup.selector.snapshot_for_delegate()
        assert isinstance(delegate, RunProjectWorkspace) and delegate is not setup.selector

        await setup.project.write_text("a.md", "changed")
        inherited = await delegate.stale_shared_files()
        await delegate.read_file("a.md")

        assert inherited is not None and inherited.changed == ("a.md",)

        assert await delegate.stale_shared_files() is None
        stale = await setup.selector.stale_shared_files()
        assert stale is not None and stale.changed == ("a.md",)


class _Stub(WrapperWorkspace):
    def __init__(
        self,
        *,
        realpath: str = "/w/a.md",
        entry: FileEntry | None = None,
        error: Exception | None = None,
        data: bytes = b"",
    ) -> None:
        super().__init__(document_workspace())
        self._realpath, self._entry, self._error, self._data = realpath, entry, error, data

    async def realpath(self, path: str) -> str:
        if self._error is not None:
            raise self._error
        return self._realpath

    async def stat(self, path: str) -> FileEntry:
        assert self._entry is not None
        return self._entry

    async def read_bytes(self, path: str) -> bytes:
        return self._data


class TestOneFile:
    async def test_a_path_that_now_leads_elsewhere_is_dropped(self) -> None:
        assert await _stale_state(_Stub(realpath="/w/other.md"), "/w/a.md", b"", 100) == (
            "dropped",
            0,
        )

    async def test_an_unknown_size_is_checked_later(self) -> None:
        entry = FileEntry(name="a.md", path="/w/a.md", is_dir=False, size=None)
        assert await _stale_state(_Stub(entry=entry), "/w/a.md", b"", 100) == ("unknown", 0)

    @pytest.mark.parametrize(
        ("error", "state"),
        [
            (NotADirectoryError(), "deleted"),
            (PermissionError(), "unknown"),
            (WorkspaceError("sandbox unreachable"), "unknown"),
        ],
    )
    async def test_a_failure_says_deleted_only_when_the_file_is_gone(
        self, error: Exception, state: str
    ) -> None:
        assert await _stale_state(_Stub(error=error), "/w/a.md", b"", 100) == (state, 0)

    async def test_a_file_that_grew_past_the_budget_is_checked_later(self) -> None:
        entry = FileEntry(name="a.md", path="/w/a.md", is_dir=False, size=4)
        stub = _Stub(entry=entry, data=b"grown past the budget")
        assert await _stale_state(stub, "/w/a.md", b"", 10) == ("unknown", 21)

    def test_a_path_outside_the_root_is_named_in_full(self) -> None:
        assert _shown("/elsewhere/a.md", "/w") == "/elsewhere/a.md"
        assert _shown("/w/a.md", "/w") == "a.md"


class _Port:
    def __init__(self, stale: StaleSharedFiles | None) -> None:
        self.stale = stale
        self.checks = 0

    async def stale_shared_files(self) -> StaleSharedFiles | None:
        self.checks += 1
        return self.stale


async def _source(path: str, authority: Authority) -> WorkspaceSource:
    workspace = AuthorityWorkspace(document_workspace(), authority=authority)
    return await WorkspaceSource.from_workspace(workspace, path)


async def _run(capability: StaleProjectFiles) -> list[ModelMessage]:
    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        return ModelResponse(parts=[TextPart("ok")])

    result = await Agent(FunctionModel(respond), capabilities=[capability]).run(
        "Summarise the plan"
    )
    return result.all_messages()


def _context(messages: list[ModelMessage]) -> ModelRequestContext:
    return ModelRequestContext(
        model=TestModel(),
        messages=messages,
        model_settings=None,
        model_request_parameters=ModelRequestParameters(),
    )


def _notices(messages: Sequence[ModelMessage]) -> list[StaleFilesPart]:
    return [part for m in messages for part in m.parts if isinstance(part, StaleFilesPart)]


class TestTheNotice:
    async def test_changed_files_reach_the_model_in_the_harness_notice(self) -> None:
        stale = StaleSharedFiles(
            ("plan.md",),
            ("old.md",),
            (await _source("plan.md", "operator"), await _source("old.md", "user")),
        )

        [notice] = _notices(await _run(StaleProjectFiles(_Port(stale))))

        assert notice.changed == ("plan.md",) and notice.deleted == ("old.md",)
        assert notice.scope == "request"
        assert notice.source.authority == "user"
        assert "`plan.md`" in str(notice.content) and "`old.md`" in str(notice.content)

    def test_the_notice_keeps_the_harness_wording(self) -> None:
        rendered = _render(("a.md",), ("b.md",), STALE_REPORTED_FILES)

        assert rendered.startswith(
            "These files changed in the workspace after you last read or wrote them"
        )
        assert "These files you read or wrote were deleted from the workspace:" in rendered

    async def test_nothing_changed_sends_nothing(self) -> None:
        port = _Port(None)

        messages = await _run(StaleProjectFiles(port))

        assert _notices(messages) == [] and port.checks == 1

    async def test_a_request_that_does_not_end_in_a_user_turn_is_not_checked(self) -> None:
        port = _Port(None)
        capability = StaleProjectFiles(port)
        resumed = [ModelRequest(parts=[UserPromptPart("hi")]), ModelResponse(parts=[TextPart("x")])]

        for messages in (resumed, []):
            await capability.before_model_request(MagicMock(), _context(messages))

        assert port.checks == 0

    async def test_the_least_trusted_source_speaks_for_the_notice(self) -> None:
        sources = [await _source("a", "operator"), await _source("b", "none")]
        assert least_trusted(sources).path == "b"


class TestTheSetting:
    def _built(self, port: object) -> list[AbstractCapability[Any]]:
        built = sandbox_module._build(
            CapabilityBuildContext(
                binding=CapabilityBinding(capability_id="sandbox"),
                config=SandboxConfig(),
                resources={PROJECT_WORKSPACE_RESOURCE: port},
            )
        )
        assert isinstance(built, CombinedCapability)
        return list(built.capabilities)

    def test_the_setting_is_off_by_default(self) -> None:
        assert Settings.model_fields["PROJECT_STALE_FILE_NOTICES"].default is False

    def test_off_adds_no_check(
        self, setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(sandbox_module.settings, "PROJECT_STALE_FILE_NOTICES", False)

        assert not any(isinstance(c, StaleProjectFiles) for c in self._built(setup.selector))

    def test_on_adds_the_check_for_a_project_workspace(
        self, setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(sandbox_module.settings, "PROJECT_STALE_FILE_NOTICES", True)

        [check] = [c for c in self._built(setup.selector) if isinstance(c, StaleProjectFiles)]

        assert check.port is setup.selector

    def test_on_without_a_project_workspace_adds_no_check(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(sandbox_module.settings, "PROJECT_STALE_FILE_NOTICES", True)
        built = build_workspace(include_execute=False)
        assert not any(isinstance(c, StaleProjectFiles) for c in built.capabilities)
