"""A run is told which shared project files changed since it read them."""

import asyncio
import json
from collections.abc import AsyncGenerator, Sequence
from contextlib import asynccontextmanager
from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import httpx
import pytest
from pydantic_ai import Agent, Authority
from pydantic_ai.capabilities import CombinedCapability
from pydantic_ai.messages import (
    ModelMessage,
    ModelRequest,
    ModelResponse,
    TextPart,
    ToolCallPart,
    UserPromptPart,
    WorkspaceSource,
)
from pydantic_ai.models import ModelRequestContext, ModelRequestParameters
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.workspaces import (
    AuthorityWorkspace,
    FileEntry,
    Workspace,
    WorkspaceError,
    WrapperWorkspace,
)
from pydantic_ai_backends.remote import wire
from pydantic_ai_backends.workspaces import SandboxdWorkspaceBackend
from pydantic_ai_harness.report_stale_files import StaleFilesPart
from pydantic_ai_harness.report_stale_files._capability import _render

from app.agents.audience import RunAudience
from app.agents.capabilities import sandbox as sandbox_module
from app.agents.capabilities._registry import CapabilityBinding, CapabilityBuildContext
from app.agents.capabilities.sandbox import SandboxConfig
from app.agents.capabilities.sandbox._project import PROJECT_WORKSPACE_RESOURCE
from app.agents.capabilities.sandbox._stale import (
    STALE_REPORTED_FILES,
    STALE_TRACKED_FILES,
    StaleProjectFiles,
    StaleSharedFiles,
    least_trusted,
    where,
)
from app.agents.deps import AgentDeps
from app.core.config import Settings
from app.core.exceptions import ExternalServiceError, NotFoundError
from app.services import run_project_workspace as module
from app.services import sandbox_workspace
from app.services.authz import PrincipalService
from app.services.authz.types import Credential, Execution, Principal
from app.services.run_project_workspace import RunProjectWorkspace, _shown, _stale_state
from tests.workspaces import document_workspace

pytestmark = [pytest.mark.anyio, pytest.mark.security]


class Counted(WrapperWorkspace):
    """The project's workspace, counting the operations a check makes on it."""

    def __init__(self, wrapped: Workspace) -> None:
        super().__init__(wrapped)
        self.calls: list[str] = []
        self.fail_next: BaseException | None = None

    async def realpath(self, path: str) -> str:
        self.calls.append("realpath")
        if self.fail_next is not None:
            error, self.fail_next = self.fail_next, None
            raise error
        return await super().realpath(path)

    async def stat(self, path: str) -> FileEntry:
        self.calls.append("stat")
        return await super().stat(path)

    async def read_bytes(self, path: str) -> bytes:
        self.calls.append("read_bytes")
        return await super().read_bytes(path)


@pytest.fixture
def setup(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    monkeypatch.setattr(module.settings, "PROJECT_STALE_FILE_NOTICES", True)
    db = MagicMock()
    state = SimpleNamespace(roll_back_next=False)

    @asynccontextmanager
    async def session() -> AsyncGenerator[MagicMock]:
        yield db
        if state.roll_back_next:
            state.roll_back_next = False
            raise ConnectionError("the transaction did not commit")

    monkeypatch.setattr(module, "get_db_context", session)
    monkeypatch.setattr(module.workspace_repo, "get_for_project", AsyncMock(return_value=None))
    monkeypatch.setattr(
        PrincipalService,
        "for_member",
        AsyncMock(
            return_value=SimpleNamespace(
                active_member_role="member",
                account_is_app_admin=False,
                custom_role_id=None,
                role_perms=None,
            )
        ),
    )
    guard = AsyncMock(
        return_value=SimpleNamespace(
            id=uuid4(),
            name="Wiki",
            backend="service",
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
    )
    selector = RunProjectWorkspace(
        document_workspace(),
        ctx,
        audience=RunAudience(user_id=ctx.user_id),
        granted_scopes=frozenset({"projects:read", "projects:write"}),
    )
    return SimpleNamespace(
        selector=selector, project=project, guard=guard, service=service, ctx=ctx, db=state
    )


def _close_fails_once(setup: SimpleNamespace) -> None:
    failure = SimpleNamespace(error=SimpleNamespace(message="The workspace could not be saved"))
    setup.service.close.side_effect = [failure, None, None, None, None]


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
        await setup.selector.read_text_file("notes/plan.md")

        await setup.project.write_text("notes/plan.md", "edited by a colleague")
        first, _, _ = await _check(setup)
        second, _, _ = await _check(setup)
        await setup.selector.read_text_file("notes/plan.md")
        after_reading, _, _ = await _check(setup)

        assert first is not None and first.changed == ("notes/plan.md",)
        assert first.deleted == ()
        assert second == first
        assert after_reading is None

    async def test_the_runs_own_write_is_not_reported(self, setup: SimpleNamespace) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("notes/plan.md", "first draft")
        await setup.selector.read_text_file("notes/plan.md")

        await setup.selector.write_file("notes/plan.md", "the agent's revision")

        assert (await _check(setup))[0] is None

    async def test_a_deleted_file_is_named_once(self, setup: SimpleNamespace) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("old.md", "to be removed")
        await setup.selector.read_text_file("old.md")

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
        await setup.selector.read_text_file("report")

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
        await setup.selector.read_text_file("shared/a.md")
        await setup.selector.read_text_file("own/b.md")

        await setup.project.write_text("shared/a.md", "changed")
        await setup.project.write_text("own/b.md", "changed")
        stale, _, _ = await _check(setup)

        assert stale is not None
        assert stale.changed == ("own/b.md", "shared/a.md")
        assert {(source.path, source.authority) for source in stale.sources} == {
            ("own/b.md", "user"),
            ("shared/a.md", "none"),
        }

    async def test_a_label_from_an_uncapped_project_workspace_speaks_at_user_authority(
        self, setup: SimpleNamespace
    ) -> None:
        """Both project backends open a plain workspace, whose files read as `operator`."""
        await setup.selector.select(uuid4())
        await setup.project.write_text("plan.md", "one")
        await setup.selector.read_text_file("plan.md")

        await setup.project.write_text("plan.md", "a member's edit")
        stale, _, _ = await _check(setup)

        assert await setup.project.authority_of("plan.md") == "operator"
        assert stale is not None and [s.authority for s in stale.sources] == ["user"]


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
            await setup.selector.read_text_file(name)

        stale, opens, calls = await _check(setup)

        assert stale is None
        assert opens == 1
        assert sorted(calls) == sorted(["realpath", "stat", "read_bytes"] * 3)

    async def test_another_projects_files_are_never_checked(self, setup: SimpleNamespace) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("a.md", "project one")
        await setup.selector.read_text_file("a.md")
        await setup.selector.select(uuid4())

        await setup.project.write_text("a.md", "changed")

        assert await _check(setup) == (None, 0, [])

    async def test_a_new_workspace_generation_does_not_check_the_old_ones_paths(
        self, setup: SimpleNamespace
    ) -> None:
        project_id = uuid4()
        await setup.selector.select(project_id)
        await setup.project.write_text("workspace/a.md", "one")
        await setup.selector.read_text_file("workspace/a.md")
        setup.guard.return_value.workspace_generation = uuid4()
        await setup.selector.select(project_id)

        await setup.project.remove("workspace/a.md")
        await setup.project.write_text("a.md", "one")

        assert await _check(setup) == (None, 0, [])

    @pytest.mark.parametrize("checking", [False, True])
    async def test_reselecting_during_close_never_moves_an_observation_to_a_new_generation(
        self, setup: SimpleNamespace, checking: bool
    ) -> None:
        project_id = uuid4()
        await setup.selector.select(project_id)
        await setup.project.write_text("a.md", "old")

        async def replace_generation(*args: object, **kwargs: object) -> None:
            setup.service.close.side_effect = None
            setup.guard.return_value.workspace_generation = uuid4()
            await setup.selector.select(project_id)

        if checking:
            await setup.selector.read_text_file("a.md")
            await setup.project.write_text("a.md", "edited")
            setup.service.close.side_effect = replace_generation
            assert await setup.selector.stale_shared_files() is None
        else:
            setup.service.close.side_effect = replace_generation
            await setup.selector.read_text_file("a.md")
        await setup.project.write_text("a.md", "new storage")
        assert await _check(setup) == (None, 0, [])

    async def test_lost_access_reports_nothing_and_keeps_the_record(
        self, setup: SimpleNamespace
    ) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("a.md", "one")
        await setup.selector.read_text_file("a.md")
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
            await setup.selector.read_text_file(name)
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
        await setup.selector.read_text_file("small.md")
        await setup.selector.read_text_file("large.md")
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
        await setup.selector.read_text_file(names[0])
        for name in names[1:-1]:
            await setup.project.write_text(name, "v1")
            await setup.selector.read_text_file(name)
        await setup.selector.read_text_file(names[0])
        await setup.project.write_text(names[-1], "v1")
        await setup.selector.read_text_file(names[-1])
        for name in names:
            await setup.project.write_text(name, "v2")

        stale, _, _ = await _check(setup)

        assert stale is not None
        assert names[0] in stale.changed and names[1] not in stale.changed
        assert stale.changed[:2] == (names[-1], names[0])

    async def test_budget_deferred_files_take_turns_without_changing_read_recency(
        self, setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(module, "STALE_CHECKED_BYTES", 10)
        monkeypatch.setattr(module, "STALE_TRACKED_FILES", 5)
        await setup.selector.select(uuid4())
        names = [f"file{i}" for i in range(5)]
        for name in names:
            await setup.project.write_text(name, "abcdef")
            await setup.selector.read_text_file(name)
            await setup.project.write_text(name, "edited")

        for name in reversed(names):
            stale, _, calls = await _check(setup)
            assert calls.count("read_bytes") == 1
            assert stale is not None and stale.changed == (name,)

        await setup.selector.write_file("sixth", "new")
        monkeypatch.setattr(module, "STALE_CHECKED_BYTES", 100)
        stale, _, _ = await _check(setup)
        assert stale is not None and stale.changed == tuple(reversed(names[1:]))

    async def test_the_byte_budget_is_shared_by_every_file_in_one_check(
        self, setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(module, "STALE_CHECKED_BYTES", 10)
        await setup.selector.select(uuid4())
        for name in ("older.md", "newer.md"):
            await setup.project.write_text(name, "abcdef")
            await setup.selector.read_text_file(name)
        await setup.project.write_text("older.md", "ghijkl")
        await setup.project.write_text("newer.md", "mnopqr")

        first, _, calls = await _check(setup)
        monkeypatch.setattr(module, "STALE_CHECKED_BYTES", 12)
        second, _, _ = await _check(setup)

        assert first is not None and first.changed == ("newer.md",)
        assert calls.count("read_bytes") == 1
        assert second is not None and second.changed == ("newer.md", "older.md")


def _digest(data: bytes) -> str:
    return sha256(data).hexdigest()


async def test_stored_probe_compares_digests_reads_no_file_and_never_flushes(
    setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    project_id = uuid4()
    setup.guard.return_value.backend = "state"
    await setup.selector.select(project_id)
    await setup.selector.write_file("a", "initial")
    digests = AsyncMock(return_value={"/a": _digest(b"new")})
    monkeypatch.setattr(module.workspace_repo, "tracked_file_digests", digests)
    setup.service.close.reset_mock()
    stale, opens, calls = await _check(setup)
    assert opens == 0 and calls == []
    assert stale is not None and stale.changed == ("a",)
    assert digests.await_args is not None
    assert digests.await_args.kwargs == {
        "organization_id": setup.ctx.organization_id,
        "project_id": project_id,
        "paths": ["/a"],
    }
    setup.service.close.assert_not_awaited()


async def test_a_workspace_older_than_its_digests_is_read_instead(
    setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup.guard.return_value.backend = "state"
    await setup.selector.select(uuid4())
    await setup.selector.write_file("a", "initial")
    monkeypatch.setattr(module.workspace_repo, "tracked_file_digests", AsyncMock(return_value=None))
    await setup.project.write_text("a", "edited!")
    stale, opens, _ = await _check(setup)
    assert opens == 1
    assert stale is not None and stale.changed == ("a",)


async def test_stored_probe_reports_changed_and_deleted_and_retries_an_undecodable_file(
    setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup.guard.return_value.backend = "state"
    await setup.selector.select(uuid4())
    for name in ("fresh", "changed", "undecodable", "deleted"):
        await setup.selector.write_file(name, "initial")
    digests = AsyncMock(
        return_value={
            "/fresh": _digest(b"initial"),
            "/changed": _digest(b"edited"),
            "/undecodable": None,
        }
    )
    monkeypatch.setattr(module.workspace_repo, "tracked_file_digests", digests)
    stale, _, _ = await _check(setup)
    assert stale is not None
    assert stale.changed == ("changed",) and stale.deleted == ("deleted",)
    stale, _, _ = await _check(setup)
    assert stale is not None and stale.changed == ("changed",) and not stale.deleted
    assert digests.await_args is not None
    assert sorted(digests.await_args.kwargs["paths"]) == ["/changed", "/fresh", "/undecodable"]


async def test_stored_probe_checks_every_tracked_file_whatever_its_size(
    setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(module, "STALE_CHECKED_BYTES", 1)
    setup.guard.return_value.backend = "state"
    await setup.selector.select(uuid4())
    await setup.selector.write_file("a", "initial")
    await setup.selector.write_file("b", "initial")
    monkeypatch.setattr(
        module.workspace_repo,
        "tracked_file_digests",
        AsyncMock(return_value={"/a": _digest(b"x" * 4096), "/b": _digest(b"y" * 4096)}),
    )
    stale, _, _ = await _check(setup)
    assert stale is not None and sorted(stale.changed) == ["a", "b"]


async def test_stored_probe_query_is_scoped_and_never_reads_the_files_column() -> None:
    db = AsyncMock()
    args = {"organization_id": uuid4(), "project_id": uuid4(), "paths": ["/a", "/missing"]}
    row = MagicMock()
    db.execute.return_value.one_or_none = row
    # No workspace, one written before digests were kept, one with none of these, and one with.
    for stored, expected in (
        (None, {}),
        ((None, True), None),
        ((None, False), {}),
        (({"/a": "00", "/b": None}, False), {"/a": "00", "/b": None}),
    ):
        row.return_value = stored
        assert await module.workspace_repo.tracked_file_digests(db, **args) == expected
    statement = db.execute.await_args.args[0]
    query = str(statement)
    assert "workspace_generation" in query and "organization_id" in query
    assert "agent_workspaces.file_digests" in query
    assert "agent_workspaces.files" not in query
    params = statement.compile().params.values()
    assert args["organization_id"] in params and args["project_id"] in params
    assert ["/a", "/missing"] in params and "state" in params


class _Body(httpx.AsyncByteStream):
    """A response body in fixed chunks, counting what the client took."""

    def __init__(self, data: bytes, chunk: int = 4) -> None:
        self.data, self.chunk, self.taken, self.closed = data, chunk, 0, False

    async def __aiter__(self) -> AsyncGenerator[bytes]:
        for start in range(0, len(self.data), self.chunk):
            piece = self.data[start : start + self.chunk]
            self.taken += len(piece)
            yield piece

    async def aclose(self) -> None:
        self.closed = True


def _answer(
    path: str, body: httpx.AsyncByteStream, *, status: int = 200, **headers: str
) -> httpx.Response:
    request = httpx.Request("POST", f"https://sandbox.test/sessions/one/{path}")
    return httpx.Response(status, stream=body, request=request, headers=headers)


class TestNativeReadLimit:
    async def test_a_response_outside_a_probe_is_untouched(self) -> None:
        body = _Body(b"whatever")
        response = _answer("run", body)
        await sandbox_workspace._limit_project_probe(response)
        assert response.stream is body

    @pytest.mark.parametrize(
        ("path", "status", "headers"),
        [
            ("run", 200, {}),
            ("files/read", wire.NOT_NATIVE_STATUS, {}),
            ("files/read", 200, {"content-encoding": "gzip"}),
            ("files/read", 200, {"content-length": "11"}),
            ("files/read", 200, {}),
            ("files/read", 200, {"content-length": "unknown"}),
            ("files/read", 200, {"content-length": "6", "transfer-encoding": "chunked"}),
        ],
        ids=[
            "shell-fallback",
            "handed-back",
            "compressed",
            "declared-too-long",
            "missing-length",
            "invalid-length",
            "chunked",
        ],
    )
    async def test_a_read_that_cannot_be_held_to_the_budget_is_refused_before_its_body(
        self, path: str, status: int, headers: dict[str, str]
    ) -> None:
        probe = sandbox_workspace.ProjectProbe(remaining=10)
        body = _Body(b"never read")
        with sandbox_workspace.project_probe.set(probe), pytest.raises(OSError):
            await sandbox_workspace._limit_project_probe(
                _answer(path, body, status=status, **headers)
            )
        assert body.taken == 0 and probe.fetched == 0

    async def test_an_inconsistent_transport_still_counts_the_bytes_it_delivers(
        self,
    ) -> None:
        probe = sandbox_workspace.ProjectProbe(remaining=6)
        body = _Body(b"grown far past the budget")
        response = _answer("files/read", body, **{"content-length": "6"})
        with sandbox_workspace.project_probe.set(probe):
            await sandbox_workspace._limit_project_probe(response)
            with pytest.raises(OSError, match="grew"):
                await response.aread()
            await response.aclose()
        assert (body.taken, probe.fetched, body.closed) == (8, 8, True)
        assert sandbox_workspace.project_probe.get() is None

    @pytest.mark.parametrize("remaining", [5, 11], ids=["exactly-the-budget", "within-it"])
    async def test_a_body_within_the_budget_is_read_and_counted(self, remaining: int) -> None:
        probe = sandbox_workspace.ProjectProbe(remaining=remaining)
        response = _answer("files/read", _Body(b"plain"), **{"content-length": "5"})
        with sandbox_workspace.project_probe.set(probe):
            await sandbox_workspace._limit_project_probe(response)
            assert await response.aread() == b"plain"
        assert probe.fetched == 5


class _Sandboxd:
    """A sandboxd serving native reads, whose files can grow between `stat` and the read."""

    def __init__(self, files: dict[str, bytes]) -> None:
        self.files = files
        self.grown: dict[str, bytes] = {}
        self.bodies: list[_Body] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        route = request.url.path
        if route == "/sessions":
            info = wire.SessionInfo(
                session_id="one",
                runtime="python",
                alive=True,
                created_at=0,
                last_activity=0,
                idle_seconds=0,
            )
            return httpx.Response(
                200, content=wire.SessionCreated(session=info, token="t").model_dump_json()
            )
        if route == "/policy":
            policy = wire.ServicePolicy(native_files=True, native_realpath=True)
            return httpx.Response(200, content=policy.model_dump_json())
        path = json.loads(request.content)["path"]
        if route.endswith("/files/realpath"):
            return httpx.Response(200, json={"path": path})
        if route.endswith("/files/stat"):
            entry = wire.FileEntry(
                name=path.rsplit("/", 1)[-1], path=path, is_dir=False, size=len(self.files[path])
            )
            return httpx.Response(200, content=entry.model_dump_json())
        assert route.endswith("/files/read"), route
        data = self.grown.get(path, self.files[path])
        body = _Body(data, chunk=64 * 1024)
        self.bodies.append(body)
        return httpx.Response(200, stream=body, headers={"content-length": str(len(data))})


class _AtRoot(WrapperWorkspace):
    async def working_dir(self) -> str:
        return "/w"


class TestOneCheckStaysWithinItsBudget:
    async def test_files_growing_between_stat_and_read_never_take_the_check_past_it(
        self, setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        kib = 1024
        files = {
            "/w/a.md": b"a" * (300 * kib),
            "/w/b.md": b"b" * (300 * kib),
            "/w/c.md": b"c" * (300 * kib),
            "/w/d.md": b"d" * (300 * kib),
        }
        server = _Sandboxd(files)
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(server.handle),
            event_hooks={"response": [sandbox_workspace._limit_project_probe]},
        )
        project = _AtRoot(
            Workspace(SandboxdWorkspaceBackend("https://sandbox.test", token="t", client=client))
        )
        setup.service.open_project.return_value = SimpleNamespace(workspace=project, row_id=None)
        await setup.selector.select(uuid4())
        for path, data in files.items():
            setup.selector._remember(
                setup.selector.project_id, setup.selector.project_generation, path, data
            )
        server.grown["/w/a.md"] = b"A" * (2 * kib * kib)
        server.grown["/w/c.md"] = b"C" * (900 * kib)
        server.grown["/w/d.md"] = b"D" * (300 * kib)

        stale = await setup.selector.stale_shared_files()
        await client.aclose()

        assert sum(body.taken for body in server.bodies) <= module.STALE_CHECKED_BYTES
        assert stale is not None and stale.changed == ("d.md",)


class TestFailures:
    async def test_a_reread_during_close_supersedes_the_pending_notice(
        self, setup: SimpleNamespace
    ) -> None:
        await setup.selector.select(uuid4())
        await setup.selector.write_file("a", "initial")
        await setup.selector.write_file("b", "initial")
        await setup.project.remove("a")
        await setup.project.write_text("b", "edited")

        async def reread(*args: object, **kwargs: object) -> None:
            setup.service.close.side_effect = None
            await setup.project.write_text("a", "restored")
            await setup.selector.read_text_file("a")
            await setup.selector.read_text_file("b")

        setup.service.close.side_effect = reread
        assert await setup.selector.stale_shared_files() is None
        await setup.project.write_text("a", "updated")
        stale = await setup.selector.stale_shared_files()
        assert stale is not None and stale.changed == ("a",) and not stale.deleted

    @pytest.mark.parametrize(
        "outage",
        [
            httpx.HTTPStatusError(
                "503",
                request=httpx.Request("POST", "http://sandboxd/files/stat"),
                response=httpx.Response(503),
            ),
            ExternalServiceError(message="The sandbox did not answer in time"),
        ],
        ids=["service-unavailable", "timeout"],
    )
    async def test_a_sandbox_outage_skips_the_check_and_the_next_one_reports(
        self, setup: SimpleNamespace, outage: Exception
    ) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("a.md", "one")
        await setup.selector.read_text_file("a.md")
        await setup.project.write_text("a.md", "changed")

        setup.project.fail_next = outage
        skipped, _, _ = await _check(setup)
        retried, _, _ = await _check(setup)

        assert skipped is None
        assert retried is not None and retried.changed == ("a.md",)

    async def test_cancellation_is_not_swallowed(self, setup: SimpleNamespace) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("a.md", "one")
        await setup.selector.read_text_file("a.md")

        setup.project.fail_next = asyncio.CancelledError()

        with pytest.raises(asyncio.CancelledError):
            await setup.selector.stale_shared_files()

    async def test_a_deletion_is_forgotten_only_after_the_check_closes_cleanly(
        self, setup: SimpleNamespace
    ) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("old.md", "to be removed")
        await setup.selector.read_text_file("old.md")
        await setup.project.remove("old.md")

        _close_fails_once(setup)
        failed, _, _ = await _check(setup)
        retried, _, _ = await _check(setup)
        after, _, _ = await _check(setup)

        assert failed is None
        assert retried is not None and retried.deleted == ("old.md",)
        assert after is None

    async def test_a_reread_that_failed_to_close_keeps_the_change_reported(
        self, setup: SimpleNamespace
    ) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("plan.md", "v1")
        await setup.selector.read_text_file("plan.md")
        await setup.project.write_text("plan.md", "v2")

        _close_fails_once(setup)
        with pytest.raises(WorkspaceError):
            await setup.selector.read_text_file("plan.md")
        stale, _, _ = await _check(setup)

        assert stale is not None and stale.changed == ("plan.md",)

    async def test_a_write_whose_transaction_rolled_back_does_not_advance_the_record(
        self, setup: SimpleNamespace
    ) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("plan.md", "v1")
        await setup.selector.read_text_file("plan.md")

        setup.db.roll_back_next = True
        with pytest.raises(ConnectionError):
            await setup.selector.write_file("plan.md", "the agent's revision")
        stale, _, _ = await _check(setup)

        assert stale is not None and stale.changed == ("plan.md",)

    async def test_a_check_that_runs_out_of_time_reports_nothing_and_runs_again(
        self, setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Waiting for the project's locks counts: the guard here is that wait."""
        await setup.selector.select(uuid4())
        await setup.project.write_text("a.md", "one")
        await setup.selector.read_text_file("a.md")
        await setup.project.write_text("a.md", "changed")
        project = setup.guard.return_value

        async def held(*_args: object, **_kwargs: object) -> SimpleNamespace:
            await asyncio.sleep(1)
            return project

        monkeypatch.setattr(module, "STALE_CHECK_SECONDS", 0.05)
        setup.guard.side_effect = held
        timed_out = await setup.selector.stale_shared_files()
        setup.guard.side_effect = None
        retried = await setup.selector.stale_shared_files()

        assert timed_out is None
        assert retried is not None and retried.changed == ("a.md",)


class TestAcrossRuns:
    async def test_a_continued_run_starts_with_no_record_and_reports_nothing(
        self, setup: SimpleNamespace
    ) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("a.md", "one")
        await setup.selector.read_text_file("a.md")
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
        await setup.selector.read_text_file("a.md")
        delegate = setup.selector.snapshot_for_delegate()
        assert isinstance(delegate, RunProjectWorkspace) and delegate is not setup.selector

        await setup.project.write_text("a.md", "changed")
        inherited = await delegate.stale_shared_files()
        await delegate.read_text_file("a.md")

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

    async def test_a_read_refused_part_way_is_charged_what_it_fetched(self) -> None:
        class Refused(_Stub):
            async def read_bytes(self, path: str) -> bytes:
                probe = sandbox_workspace.project_probe.get()
                assert probe is not None and probe.remaining == 10
                probe.fetched = 12
                raise OSError("Project file grew beyond the notice budget")

        entry = FileEntry(name="a.md", path="/w/a.md", is_dir=False, size=4)
        assert await _stale_state(Refused(entry=entry), "/w/a.md", b"", 10) == ("unknown", 12)

    async def test_a_backend_whose_read_takes_its_own_size_is_not_read(self) -> None:
        class Unbounded(_Stub):
            @property
            def backend(self) -> object:
                return object()

            async def read_bytes(self, path: str) -> bytes:
                pytest.fail("an unbounded read was made")

        entry = FileEntry(name="a.md", path="/w/a.md", is_dir=False, size=4)
        assert await _stale_state(Unbounded(entry=entry), "/w/a.md", b"", 10) == ("unknown", 0)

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
            project_id=uuid4(),
            project_tools=True,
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


class TestWhereTheFilesAre:
    async def test_the_notice_names_the_project_and_its_file_tool_beside_a_same_named_file(
        self, setup: SimpleNamespace
    ) -> None:
        project_id = uuid4()
        await setup.selector.select(project_id)
        await setup.selector.original.write_text("plan.md", "the agent's own plan")
        await setup.project.write_text("plan.md", "the project's plan")
        await setup.selector.read_text_file("plan.md")
        await setup.project.write_text("plan.md", "a member's edit")

        [notice] = _notices(await _run(StaleProjectFiles(setup.selector)))

        assert notice.changed == ("plan.md",)
        assert f"selected shared project {project_id}" in str(notice.content)
        assert "`read_current_project_file`" in str(notice.content)

    def test_on_the_project_executor_the_file_tools_read_the_paths(self) -> None:
        project_id = uuid4()
        stale = StaleSharedFiles(("a.md",), (), (), project_id=project_id, project_tools=False)

        assert where(stale) == (
            f"These paths are in the selected shared project {project_id}. "
            "The file tools read them there."
        )


def _reading_model(path: str) -> FunctionModel:
    def respond(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        if len(messages) == 1:
            return ModelResponse(parts=[ToolCallPart("read_current_project_file", {"path": path})])
        return ModelResponse(parts=[TextPart("ok")])

    return FunctionModel(respond)


class TestWhoIsTold:
    async def test_a_read_through_the_project_mcp_tools_is_reported_without_a_sandbox(
        self, setup: SimpleNamespace
    ) -> None:
        """The runner adds the check for any run with a project workspace; nothing here is Sandbox."""
        await setup.selector.select(uuid4())
        await setup.project.write_text("a.md", "one")
        tools = FunctionToolset[AgentDeps]()

        @tools.tool_plain
        async def read_current_project_file(path: str) -> str:
            read = await setup.selector.read_text_file(path)
            await setup.project.write_text(path, "a colleague's edit")
            return read

        agent = Agent(
            _reading_model("a.md"),
            toolsets=[tools],
            capabilities=[StaleProjectFiles(setup.selector)],
        )
        result = await agent.run("Summarise a.md")

        [notice] = _notices(result.all_messages())
        assert notice.changed == ("a.md",)

    async def test_a_delegate_is_told_about_its_own_reads_in_its_pinned_workspace(
        self, setup: SimpleNamespace
    ) -> None:
        await setup.selector.select(uuid4())
        await setup.project.write_text("a.md", "one")
        delegate = setup.selector.snapshot_for_delegate()
        tools = FunctionToolset[AgentDeps]()

        @tools.tool_plain
        async def read_current_project_file(path: str) -> str:
            assert isinstance(delegate, RunProjectWorkspace)
            read = await delegate.read_text_file(path)
            await setup.project.write_text(path, "a colleague's edit")
            return read

        agent = Agent(_reading_model("a.md"), toolsets=[tools], capabilities=[StaleProjectFiles()])
        result = await agent.run("Summarise a.md", workspace=delegate)

        [notice] = _notices(result.all_messages())
        assert notice.changed == ("a.md",)
        assert await setup.selector.stale_shared_files() is None

    async def test_without_a_project_workspace_nothing_is_checked(self) -> None:
        messages = await _run(StaleProjectFiles())

        assert _notices(messages) == []


class TestTheSetting:
    async def test_off_adds_no_check(
        self, setup: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(module.settings, "PROJECT_STALE_FILE_NOTICES", False)
        await setup.selector.select(uuid4())
        await setup.selector.write_file("a", "initial")
        assert await _check(setup) == (None, 0, [])

    async def test_delegates_use_the_runtime_snapshot(self, setup: SimpleNamespace) -> None:
        await setup.selector.select(uuid4())
        await setup.selector.write_file("plan", "one")
        child = setup.selector.snapshot_for_delegate()
        await setup.project.write_text("plan", "two")
        await setup.selector.read_text_file("plan")
        hook = StaleProjectFiles()
        assert not _notices(await _run(hook))
        for workspace in (child, WrapperWorkspace(child)):
            ctx = MagicMock(workspace=workspace)
            await hook.before_model_request(ctx, _context([ModelRequest(parts=[])]))
            assert ctx.enqueue.call_args.args[0].changed == ("plan",)

    def test_the_setting_is_off_by_default(self) -> None:
        assert Settings.model_fields["PROJECT_STALE_FILE_NOTICES"].default is False

    def test_the_sandbox_capability_adds_no_check_of_its_own(self, setup: SimpleNamespace) -> None:
        built = sandbox_module._build(
            CapabilityBuildContext(
                binding=CapabilityBinding(capability_id="sandbox"),
                config=SandboxConfig(),
                resources={PROJECT_WORKSPACE_RESOURCE: setup.selector},
            )
        )

        assert isinstance(built, CombinedCapability)
        assert not any(isinstance(c, StaleProjectFiles) for c in built.capabilities)
