"""The workspace an agent works in: who shares it, and what it refuses.

Most of this platform's value is in what it refuses, and a workspace has three
refusals worth more than the feature itself:

* a run in one organization cannot reach another organization's files;
* a scope the run cannot key is refused by name rather than falling back to a
  broader one, because the fallback would merge strangers' workspaces silently;
* a write past the storage ceiling is rejected with a message the model reads,
  rather than accepted and dropped in a `finally` block.
"""

import errno
import json
import logging
import os
import threading
from collections.abc import AsyncGenerator, Mapping, Sequence
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import httpx
import pytest
from pydantic_ai import Agent
from pydantic_ai.capabilities import AbstractCapability, CombinedCapability
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart, ToolReturnPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.toolsets import FunctionToolset, WrapperToolset
from pydantic_ai.toolsets.abstract import ToolsetTool
from pydantic_ai.workspaces import (
    CommandResult,
    LocalWorkspaceBackend,
    WorkspaceCommand,
    WorkspaceRef,
    WorkspaceUnavailableError,
)
from pydantic_ai_backends import ConsoleCapability, FileInfo, StateBackend
from pydantic_ai_backends.remote import WorkspaceArchiveError, WorkspaceTree

from app.agents.capabilities import build as build_capabilities
from app.agents.capabilities import get as get_capability
from app.agents.capabilities._registry import CapabilityBinding
from app.agents.capabilities.approval import approval_required_tools
from app.agents.capabilities.sandbox import SandboxConfig
from app.agents.capabilities.sandbox._capability import build_workspace
from app.agents.capabilities.sandbox._capped import CappedStateBackend, document_size
from app.agents.capabilities.sandbox._identity import (
    MAX_SESSION_ID,
    WorkspaceIdentity,
    WorkspaceScopeUnavailable,
    scope_key,
)
from app.agents.capabilities.sandbox._recording import RecordingWorkspace
from app.agents.capabilities.tool_output_limits import OVERFLOW_PREFIX, WorkspaceOverflowStore
from app.agents.spec import AgentSpec
from app.core import background
from app.core.exceptions import (
    AlreadyExistsError,
    BadRequestError,
    ExportTooLargeError,
    ExternalServiceError,
    NotFoundError,
)
from app.core.permissions import AuthContext, OrgRoleName
from app.db.models.pending_sandbox_destroy import PendingSandboxDestroy
from app.db.models.sandbox_connection import SandboxConnection
from app.repositories import agent_workspace as workspace_repo
from app.services import sandbox_workspace
from app.services.sandbox_connection import ResolvedConnection, SandboxConnectionService
from app.services.sandbox_runtimes import CATALOG
from app.services.sandbox_workspace import (
    RETRY_CAP,
    SandboxWorkspaceService,
    WorkspaceContents,
    _keyed_runtime,
    browsable,
    next_destroy_attempt,
    retry_pending_destroys,
    sandbox_config,
)
from tests.workspaces import document_workspace

pytestmark = pytest.mark.anyio


@pytest.fixture(autouse=True)
def conversation_writers(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    from app.services import workspace_turn_guard

    running, pending = AsyncMock(return_value=False), AsyncMock(return_value=False)
    monkeypatch.setattr(workspace_turn_guard, "try_hold_subject", AsyncMock(return_value=True))
    monkeypatch.setattr(workspace_turn_guard.run_repo, "has_running_in_conversation", running)
    monkeypatch.setattr(workspace_turn_guard.change_repo, "has_pending_revert", pending)
    return SimpleNamespace(running=running, pending=pending)


@pytest.fixture(autouse=True)
def no_project_recovery_copies(monkeypatch):
    monkeypatch.setattr(workspace_repo, "project_recovery_candidates", AsyncMock(return_value=[]))


@pytest.fixture
def mock_db_session() -> AsyncMock:
    session = AsyncMock()
    # These conversation fixtures do not belong to a project workspace.
    session.scalar = AsyncMock(return_value=None)
    session.info = {}
    session.begin_nested = MagicMock(return_value=MagicMock())
    return session


def _ctx(organization_id: UUID | None = None) -> AuthContext:
    return AuthContext(
        user_id=uuid4(),
        organization_id=organization_id or uuid4(),
        role=OrgRoleName.OWNER,
    )


def _identity(**overrides: object) -> WorkspaceIdentity:
    defaults: dict[str, object] = {
        "organization_id": uuid4(),
        "agent_id": uuid4(),
        "run_id": uuid4(),
        "conversation_id": uuid4(),
        "user_id": "user-1",
    }
    return WorkspaceIdentity(**{**defaults, **overrides})  # type: ignore[arg-type]


def _spec(**config: object) -> AgentSpec:
    return AgentSpec(
        name="Analyst",
        capabilities=[{"id": "sandbox", "config": config}],
    )


def _resolved(
    *,
    kind: str = "docker",
    base_url: str | None = "http://sandboxd:8080",
    default_runtime: str | None = None,
    token: str = "service-token",
) -> ResolvedConnection:
    """A registered connection with its credential already unsealed.

    Where a sandbox runs is a row now, not a setting, so every container-backed
    test resolves one. The vault half is exercised in `tests/test_secrets.py`
    and the resolution half in `tests/test_sandbox_connections.py`; here the
    question is only what the workspace service does with the answer.
    """
    row = SandboxConnection(
        id=uuid4(),
        kind=kind,
        base_url=base_url,
        default_runtime=default_runtime,
        name="Local Docker",
        secure_access=False,
    )
    return ResolvedConnection(row=row, token=token)


@pytest.fixture(autouse=True)
def legacy_filesystem_policy(monkeypatch: pytest.MonkeyPatch) -> None:
    """Workspace unit fakes represent legacy hosts; mount admission has its own tests."""
    monkeypatch.setattr(
        SandboxConnectionService, "supports_project_filesystem", AsyncMock(return_value=False)
    )


def _serve(monkeypatch, resolved: ResolvedConnection | Exception) -> None:
    async def _resolve(self, ctx, connection_id):
        if isinstance(resolved, Exception):
            raise resolved
        return resolved

    monkeypatch.setattr(SandboxConnectionService, "assert_workspace_kind", AsyncMock())
    monkeypatch.setattr(SandboxConnectionService, "resolve", _resolve)
    # Teardown resolves the same connection without the switched-off check.
    monkeypatch.setattr(SandboxConnectionService, "resolve_for_teardown", _resolve)


class _ClosesItsClient:
    """Base for the archive fakes below, giving them the method the real one has.

    `WorkspaceArchive` builds and owns an `httpx.Client` unless it is handed one,
    and `close()` is what releases it. Every fake here was a bare class without the
    method, so nothing in this file could tell a closed client from an abandoned
    one - which is how `_archive` came to leak a connection pool on every read
    while the coverage report read as complete. Inheriting it means a fake that
    would break if the service stopped closing.
    """

    closed = False

    def close(self) -> None:
        self.closed = True

    def ls(self, session_id: str, path: str = ".") -> list[dict[str, object]]:
        return []

    def tree(
        self, session_id: str, path: str = ".", *, max_depth: int, max_entries: int
    ) -> WorkspaceTree:
        """The service's `/tree`, walked over this fake's `ls` the way it walks disk.

        A directory below the start that raises is left out and marks the
        listing truncated; the start's failure is raised.
        """
        found: list[FileInfo] = []
        truncated = False
        queue = [(path, 1)]
        while queue:
            directory, depth = queue.pop(0)
            try:
                entries = self.ls(session_id, directory)
            except Exception:
                if depth == 1:
                    raise
                truncated = True
                continue
            for entry in entries:
                if len(found) == max_entries:
                    return WorkspaceTree(entries=found, truncated=True)
                found.append(cast(FileInfo, entry))
                if not entry.get("is_dir"):
                    continue
                if depth < max_depth:
                    queue.append((str(entry.get("path")), depth + 1))
                else:
                    truncated = True
        return WorkspaceTree(entries=found, truncated=truncated)

    def trees(
        self, session_ids: Sequence[str], path: str = ".", *, max_depth: int, max_entries: int
    ) -> dict[str, WorkspaceTree | WorkspaceArchiveError]:
        """The service's `/trees`: each workspace's `tree`, its failure answered on its own."""
        self.trees_asked = [*getattr(self, "trees_asked", []), list(session_ids)]
        answers: dict[str, WorkspaceTree | WorkspaceArchiveError] = {}
        for session_id in session_ids:
            try:
                answers[session_id] = self.tree(
                    session_id, path, max_depth=max_depth, max_entries=max_entries
                )
            except Exception as exc:
                answers[session_id] = WorkspaceArchiveError(str(exc))
        return answers


class TestWhoSharesAWorkspace:
    def test_two_organizations_never_share_a_key(self):
        """The refusal this whole feature is measured against."""
        conversation = uuid4()
        agent = uuid4()
        first = _identity(organization_id=uuid4(), agent_id=agent, conversation_id=conversation)
        second = _identity(organization_id=uuid4(), agent_id=agent, conversation_id=conversation)

        assert scope_key(first, "conversation", "state") != scope_key(
            second, "conversation", "state"
        )

    def test_the_same_conversation_returns_to_the_same_workspace(self):
        identity = _identity()

        assert scope_key(identity, "conversation", "state") == scope_key(
            _identity(
                organization_id=identity.organization_id,
                agent_id=identity.agent_id,
                conversation_id=identity.conversation_id,
                run_id=uuid4(),
            ),
            "conversation",
            "state",
        )

    def test_a_run_scoped_workspace_is_new_every_turn(self):
        identity = _identity()
        next_turn = _identity(
            organization_id=identity.organization_id,
            agent_id=identity.agent_id,
            conversation_id=identity.conversation_id,
        )

        assert scope_key(identity, "run", "state") != scope_key(next_turn, "run", "state")

    def test_a_user_workspace_is_per_agent(self):
        """Files gathered for one agent are not another agent's to read."""
        organization = uuid4()
        first = _identity(organization_id=organization, agent_id=uuid4())
        second = _identity(organization_id=organization, agent_id=uuid4())

        assert scope_key(first, "user", "state") != scope_key(second, "user", "state")

    def test_two_user_ids_differing_only_in_punctuation_do_not_collide(self):
        """Sanitising instead of hashing mapped `a.b` and `ab` onto one workspace."""
        agent, organization = uuid4(), uuid4()
        dotted = _identity(organization_id=organization, agent_id=agent, user_id="a.b")
        plain = _identity(organization_id=organization, agent_id=agent, user_id="ab")

        assert scope_key(dotted, "user", "state") != scope_key(plain, "user", "state")

    def test_changing_the_backend_does_not_reattach_to_the_old_workspace(self):
        """A stored document and a container's volume are not the same thing."""
        identity = _identity()

        assert scope_key(identity, "conversation", "state") != scope_key(
            identity, "conversation", "service"
        )

    def test_changing_the_host_does_not_reattach_to_the_old_ones_workspace(self):
        """Two `sandboxd` installations are not the same thing either.

        Both were `service`, so both got the letter `x` and the same key -
        a moved agent found the row created for the host it had left. The run
        then wrote to the new host while every read (the file panel, the browser,
        the purge on delete) resolved the host *from that row*.
        """
        identity = _identity()

        assert scope_key(identity, "conversation", "service", uuid4()) != scope_key(
            identity, "conversation", "service", uuid4()
        )

    def test_the_same_host_still_reattaches(self):
        """The point of a key is that a second turn finds the first turn's files."""
        identity = _identity()
        host = uuid4()

        assert scope_key(identity, "conversation", "service", host) == scope_key(
            identity, "conversation", "service", host
        )

    def test_changing_the_runtime_does_not_reattach_to_the_old_ones_workspace(self):
        """A session's image is chosen when it is created and never again, so the
        old key on a new runtime attaches to a container of the old one."""
        identity = _identity()
        host = uuid4()

        assert scope_key(identity, "conversation", "service", host, "desktop") != scope_key(
            identity, "conversation", "service", host, "python"
        )

    def test_the_default_runtime_keeps_the_key_it_had(self):
        """Every workspace opened before the runtime was keyed was keyed as this."""
        identity = _identity()
        host = uuid4()

        assert scope_key(identity, "conversation", "service", host, None) == scope_key(
            identity, "conversation", "service", host
        )

    def test_a_stored_workspace_keys_on_no_host_at_all(self):
        """It runs on none, so folding one in would be inventing a distinction."""
        identity = _identity()

        assert scope_key(identity, "conversation", "state") == scope_key(
            identity, "conversation", "state", None
        )

    @pytest.mark.parametrize("scope", ["run", "conversation", "channel", "user", "agent"])
    def test_every_key_fits_what_the_service_accepts(self, scope: str):
        """`sandboxd` rejects an id over 64 characters, on the first tool call.

        60 with a host and a runtime folded in, against the 44 a stored workspace
        takes - so this is the case that has to be checked, not the shorter one.
        """
        identity = _identity(user_id="U" * 200, channel_key="C" * 200)

        assert (
            len(scope_key(identity, scope, "service", uuid4(), "r" * 64))  # type: ignore[arg-type]
            <= MAX_SESSION_ID
        )

    @pytest.mark.parametrize("scope", ["run", "conversation", "channel", "user", "agent"])
    def test_a_runtime_is_folded_in_without_cutting_the_subject(self, scope: str):
        """Truncation cuts from the end, which is the subject - the part that says
        whose workspace it is. 60 characters with a host and a runtime leaves it whole."""
        identity = _identity(user_id="U" * 200, channel_key="C" * 200)

        key = scope_key(identity, scope, "service", uuid4(), "r" * 64)  # type: ignore[arg-type]

        assert key.endswith(scope_key(identity, scope, "state").rsplit("-", 1)[1])  # type: ignore[arg-type]

    def test_a_conversation_scope_with_no_conversation_is_refused(self):
        with pytest.raises(WorkspaceScopeUnavailable):
            scope_key(_identity(conversation_id=None), "conversation", "state")

    def test_a_user_scope_with_no_user_is_refused(self):
        """Rather than falling back and merging strangers' files."""
        with pytest.raises(WorkspaceScopeUnavailable):
            scope_key(_identity(user_id=None), "user", "state")

    def test_a_channel_scope_in_web_chat_is_refused_by_name(self):
        """There is no channel above a web conversation. Falling back to the
        conversation would look like it worked and quietly mean something else."""
        with pytest.raises(WorkspaceScopeUnavailable) as refused:
            scope_key(_identity(channel_key=None), "channel", "state")

        assert "messaging channel" in str(refused.value)

    def test_two_agents_in_one_channel_do_not_share_a_workspace(self):
        """Putting both bots in a room is not a request that either read the
        other's files."""
        organization = uuid4()
        first = _identity(organization_id=organization, agent_id=uuid4(), channel_key="C123")
        second = _identity(organization_id=organization, agent_id=uuid4(), channel_key="C123")

        assert scope_key(first, "channel", "state") != scope_key(second, "channel", "state")

    def test_threads_in_one_channel_share_it(self):
        """The reason `channel` exists: `conversation` scope on Slack is one
        workspace per thread, which is fifty containers in a busy channel."""
        agent, organization = uuid4(), uuid4()
        first = _identity(
            organization_id=organization,
            agent_id=agent,
            conversation_id=uuid4(),
            channel_key="C123",
        )
        second = _identity(
            organization_id=organization,
            agent_id=agent,
            conversation_id=uuid4(),
            channel_key="C123",
        )

        assert scope_key(first, "channel", "state") == scope_key(second, "channel", "state")


class TestTheStorageCeiling:
    def test_a_write_past_the_ceiling_is_refused_and_rolled_back(self):
        document = CappedStateBackend(max_bytes=400)
        document.write_bytes("/keep.txt", b"hello")

        with pytest.raises(OSError, match="workspace is full") as refused:
            document.write_bytes("/huge.txt", b"x" * 5000)

        assert refused.value.errno == errno.ENOSPC
        assert document.exists("/keep.txt")
        assert not document.exists("/huge.txt")

    def test_a_refused_write_records_none_of_the_directories_it_would_have_made(self):
        """A write records its parents; refused, it must leave the listing as it
        was, or the next turn's `ls` shows empty folders for a file that never
        existed."""
        document = CappedStateBackend(max_bytes=400)

        with pytest.raises(OSError):
            document.write_bytes("/reports/2026/huge.txt", b"x" * 5000)

        assert document.directories == set()
        assert not document.exists("/reports")

    def test_the_advice_names_only_what_the_agent_can_actually_do(self):
        """It used to say "Delete or shorten something first".

        The console has no delete, so the first half of the advice sent the model
        looking for a tool that does not exist. Shortening and overwriting are the
        two moves it has.
        """
        document = CappedStateBackend(max_bytes=400)

        with pytest.raises(OSError) as refused:
            document.write_bytes("/huge.txt", b"x" * 5000)

        assert "delete" not in str(refused.value).lower()
        assert "Shorten or overwrite" in str(refused.value)

    def test_overwriting_a_big_file_with_a_small_one_frees_the_room(self):
        """The move the message recommends, so it had better work - the check is
        on the resulting size, so a write that shrinks the document passes."""
        document = CappedStateBackend(max_bytes=500)
        document.write_bytes("/big.txt", b"x" * 200)

        document.write_bytes("/big.txt", b"small")

        assert document.read_bytes("/big.txt") == b"small"

    def test_a_document_stored_under_a_higher_ceiling_can_only_shrink(self):
        """`SANDBOX_STATE_MAX_BYTES` lowered beneath a stored document: growing it
        is refused, shrinking it is not."""
        stored = StateBackend()
        stored.write_bytes("/big.txt", b"x" * 1000)
        document = CappedStateBackend(stored.files, max_bytes=400)

        with pytest.raises(OSError):
            document.write_bytes("/more.txt", b"y")
        document.write_bytes("/big.txt", b"small")

        assert document_size(document.files) <= 400

    def test_the_digest_stored_for_each_file_counts_toward_the_ceiling(self):
        """Each file's digest repeats its path, so long paths would grow the row uncounted."""
        path = "/" + "p" * 2000
        stored = StateBackend()
        stored.write_bytes(path, b"")
        serialised = json.dumps(stored.files, ensure_ascii=False) + json.dumps(
            sorted(stored.directories), ensure_ascii=False
        )
        without_digests = len(serialised.encode("utf-8"))
        document = CappedStateBackend(max_bytes=without_digests + 100)

        with pytest.raises(OSError, match="workspace is full"):
            document.write_bytes(path, b"")
        assert document_size(stored.files, stored.directories) > without_digests + 2000 + 64

    def test_the_running_measure_is_the_stored_size(self):
        """`stored_size()` must agree with what the store is charged, byte for byte."""
        document = CappedStateBackend(max_bytes=10_000_000)
        assert document.stored_size() == document_size(document.files, document.directories)
        document.write_bytes("/notes/żółw.md", 'zażółć gęślą jaźń\n"quoted"'.encode())
        document.write_bytes("/bin/chart.png", bytes(range(256)))
        document.write_bytes("/a/b/c/deep.txt", b"deep")
        document.write_bytes("/notes/żółw.md", b"shorter")
        document.remove("/bin/chart.png")
        document.make_dir("/empty")

        assert document.stored_size() == document_size(document.files, document.directories)

    def test_a_write_serialises_only_the_file_it_wrote(self, monkeypatch):
        """Dumping the whole document per write cost its size on the event loop."""
        from app.agents.capabilities.sandbox import _capped

        document = CappedStateBackend(max_bytes=10_000_000)
        for index in range(20):
            document.write_bytes(f"/f{index}.txt", b"x" * 1000)
        measured: list[str] = []
        real = _capped._entry_size

        def counted(path: str, data: Any) -> int:
            measured.append(path)
            return real(path, data)

        monkeypatch.setattr(_capped, "_entry_size", counted)
        document.write_bytes("/f3.txt", b"changed")

        assert measured == ["/f3.txt"]

    def test_a_failing_write_is_reported_as_itself_rather_than_measured(self):
        """A path the document rejects never reaches the ceiling check."""
        document = CappedStateBackend(max_bytes=400)
        document.make_dir("/out")

        with pytest.raises(IsADirectoryError):
            document.write_bytes("/out", b"x")

    async def test_the_model_reads_the_refusal_through_the_workspace(self):
        """Refused on the way in, so the tool call that wrote it fails - rather
        than the flush dropping the file after the model was told it was kept."""
        workspace = document_workspace(CappedStateBackend(max_bytes=400))

        with pytest.raises(OSError, match="workspace is full"):
            await workspace.write_text("/huge.txt", "x" * 5000)

        assert not await workspace.exists("/huge.txt")

    def test_directories_count_against_the_ceiling(self):
        """Every parent of a path is a directory stored beside the files, so a
        path nested deep enough would otherwise grow the row uncounted."""
        document = CappedStateBackend(max_bytes=4096)
        deep = "/" + "/".join(f"level{n}" for n in range(200)) + "/f.txt"

        with pytest.raises(OSError, match="workspace is full"):
            document.write_bytes(deep, b"x")

        assert document.files == {}
        assert document.directories == set()

    def test_size_is_measured_as_the_document_that_gets_stored(self):
        document = StateBackend()
        document.write_bytes("/a.txt", b"x")

        assert document_size(document.files) > 0
        assert "CappedStateBackend" in repr(CappedStateBackend(max_bytes=1))


class TestReadingTheSpec:
    def test_an_agent_without_the_capability_has_no_workspace(self):
        assert sandbox_config(AgentSpec(name="Plain")) is None

    def test_a_disabled_binding_is_no_workspace(self):
        spec = AgentSpec(
            name="Off", capabilities=[{"id": "sandbox", "config": {}, "enabled": False}]
        )

        assert sandbox_config(spec) is None

    def test_the_defaults_are_the_ones_every_deployment_can_run(self):
        config = sandbox_config(_spec())

        assert config == SandboxConfig(backend="state", session_scope="conversation")


class TestApprovalIsPerTool:
    def test_nothing_is_gated_until_somebody_asks(self):
        """Not even `execute`. A gate nobody chose parked runs in channels and
        routines where nobody was there to answer it, so the author decides -
        per tool, or for the whole capability.
        """
        assert approval_required_tools(_spec()) == frozenset()

    def test_a_binding_still_overrides_the_code(self):
        spec = AgentSpec(
            name="Careful",
            capabilities=[
                {"id": "sandbox", "config": {}, "tool_approval": {"read_file": "required"}}
            ],
        )

        assert "read_file" in approval_required_tools(spec)

    def test_renaming_a_tool_keeps_its_gate(self):
        """The failure this is guarding: a renamed `execute` running unattended."""
        spec = AgentSpec(
            name="Renamed",
            capabilities=[
                {
                    "id": "sandbox",
                    "config": {},
                    "tool_overrides": {"execute": {"name": "run_it"}},
                    "tool_approval": {"execute": "required"},
                }
            ],
        )

        gated = approval_required_tools(spec)

        assert "run_it" in gated
        assert "execute" not in gated


def _console_tools(built: list[AbstractCapability[Any]]) -> dict[str, ToolsetTool[Any]]:
    """The tools the sandbox binding offers the model, by id.

    The binding is a combination - a workspace for the runs nobody opened one for,
    and the console, plus the project selection toolset. This helper selects
    only the console tools, whose descriptions share the console text contract.
    """
    (combined,) = built
    assert isinstance(combined, CombinedCapability)
    (console,) = [c for c in combined.capabilities if isinstance(c, ConsoleCapability)]
    toolset = console.get_toolset()
    assert isinstance(toolset, WrapperToolset)
    assert isinstance(toolset.wrapped, FunctionToolset)
    return toolset.wrapped.tools


class TestBuildingTheCapability:
    def test_without_a_backend_the_workspace_is_in_memory(self):
        """A preview has nowhere durable to write, which is not an error."""
        tools = _console_tools(build_capabilities([CapabilityBinding(capability_id="sandbox")]))

        assert "write_file" in tools

    def test_turning_the_shell_off_removes_it_rather_than_gating_it(self):
        tools = _console_tools(
            build_capabilities(
                [CapabilityBinding(capability_id="sandbox", config={"include_execute": False})]
            )
        )

        assert "execute" not in tools

    def test_the_catalog_shows_the_first_sentence_the_model_reads(self):
        """One source, two lengths - not two copies, which drift unreported.

        The Builder shows `TOOL_TEXT[id].summary` beside an approval checkbox and
        the model reads that same sentence followed by the usage and the return
        shape. A paraphrase written here instead would leave the person deciding
        what to allow and the model deciding when to act reading different text.

        The `<summary>` opening it is pydantic-ai's own shape for a tool that
        says what it returns, which is what every docstring-built tool in this
        product already sends - `create_chart` included.
        """
        definition = get_capability("sandbox")
        tools = _console_tools(build_capabilities([CapabilityBinding(capability_id="sandbox")]))

        metadata = {tool.id: tool for tool in definition.tools}
        for tool_id, tool in tools.items():
            described = tool.tool_def.description
            assert described is not None
            assert described.startswith(f"<summary>{metadata[tool_id].description}")

    def test_the_catalog_shows_a_sentence_rather_than_the_whole_prompt(self):
        """`execute` used to render 2501 characters beside a checkbox."""
        definition = get_capability("sandbox")

        execute = next(tool for tool in definition.tools if tool.id == "execute")

        assert len(execute.description) < 100

    def test_the_model_is_not_told_how_to_use_git_in_a_scratch_workspace(self):
        """`profile="agent"` - the workspace dies with its conversation."""
        tools = _console_tools(build_capabilities([CapabilityBinding(capability_id="sandbox")]))

        described = tools["execute"].tool_def.description
        assert described is not None
        assert "git add -A" not in described

    def test_the_background_shells_are_not_offered(self):
        tools = _console_tools(build_capabilities([CapabilityBinding(capability_id="sandbox")]))

        assert "run_in_background" not in tools

    def test_no_backend_demands_a_credential_on_the_binding(self):
        """The credential moved to the connection, and that is the point.

        A key on a capability binding is a key per agent; a sandbox credential
        authorises running commands on a host, which is a property of the host
        rather than of whoever happens to be pointed at it. Leaving the old
        requirement in place would have asked every author for a token they have
        no business holding.
        """
        definition = get_capability("sandbox")

        assert not definition.needs_secret(SandboxConfig(backend="state"))
        assert not definition.needs_secret(SandboxConfig(backend="service"))


class TestOpeningAndClosing:
    async def test_an_agent_without_a_workspace_opens_nothing(self, mock_db_session):
        service = SandboxWorkspaceService(mock_db_session)

        assert await service.open(AgentSpec(name="Plain"), ctx=_ctx(), identity=_identity()) is None

    async def test_a_computer_workspace_with_none_chosen_is_refused_or_deferred(
        self, mock_db_session
    ):
        """Refused where nobody can be asked; deferred where the run can ask on use."""
        service = SandboxWorkspaceService(mock_db_session)
        spec = _spec(backend="local")

        with pytest.raises(BadRequestError, match="uses your computer"):
            await service.open(spec, ctx=_ctx(), identity=_identity())
        opened = await service.open(spec, ctx=_ctx(), identity=_identity(), defer_local=True)
        assert opened is None

    async def test_a_run_scoped_state_workspace_needs_no_row(self, monkeypatch, mock_db_session):
        created = AsyncMock()
        monkeypatch.setattr(workspace_repo, "create", created)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(session_scope="run"), ctx=_ctx(), identity=_identity())

        assert workspace is not None
        assert workspace.row_id is None
        created.assert_not_called()

    async def test_a_stored_document_comes_back_on_the_next_turn(
        self, monkeypatch, mock_db_session
    ):
        stored = StateBackend()
        stored.write_bytes("/report.md", b"the numbers")
        row = _row(files=dict(stored.files))
        monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "touch", AsyncMock(return_value=row))
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(), ctx=_ctx(), identity=_identity())

        assert workspace is not None
        assert "the numbers" in await workspace.workspace.read_text("/report.md")

    async def test_closing_stores_what_the_run_wrote(self, monkeypatch, mock_db_session):
        row = _row()
        monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=None))
        monkeypatch.setattr(workspace_repo, "create", AsyncMock(return_value=row))
        saved = AsyncMock(return_value=row)
        monkeypatch.setattr(workspace_repo, "save_files", saved)
        mock_db_session.get = AsyncMock(return_value=row)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(), ctx=_ctx(), identity=_identity())
        assert workspace is not None
        await workspace.workspace.write_text("/notes.txt", "kept")
        await service.close(workspace)

        assert "/notes.txt" in saved.await_args.kwargs["files"]
        assert saved.await_args.kwargs["bytes_total"] > 0

    async def test_a_directory_the_agent_made_is_kept_beside_its_files(
        self, monkeypatch, mock_db_session
    ):
        """`mkdir out` with nothing in it yet is still the agent's work: the next
        turn's listing has to show it, so the document stores directories too."""
        row = _row()
        monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=None))
        monkeypatch.setattr(workspace_repo, "create", AsyncMock(return_value=row))
        saved = AsyncMock(return_value=row)
        monkeypatch.setattr(workspace_repo, "save_files", saved)
        mock_db_session.get = AsyncMock(return_value=row)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(), ctx=_ctx(), identity=_identity())
        assert workspace is not None
        await workspace.workspace.make_dir("/out")
        await WorkspaceOverflowStore(workspace.workspace).write("run-1/call-1.0", b"y")
        await service.close(workspace)

        # The spill's directories go with the spill.
        assert saved.await_args.kwargs["directories"] == ["/out"]

    async def test_a_stored_directory_comes_back_on_the_next_turn(
        self, monkeypatch, mock_db_session
    ):
        row = _row(files={}, directories=["/out"])
        monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "touch", AsyncMock(return_value=row))
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(), ctx=_ctx(), identity=_identity())

        assert workspace is not None
        [entry] = await workspace.workspace.list_dir("/")
        assert (entry.name, entry.is_dir) == ("out", True)

    async def test_closing_nothing_is_not_an_error(self, mock_db_session):
        await SandboxWorkspaceService(mock_db_session).close(None)

    async def test_a_spill_is_not_persisted_so_it_cannot_outlive_the_run(
        self, monkeypatch, mock_db_session
    ):
        """#803: a `tool_output_limits` spill is a within-run artefact.

        On a longer-scoped state workspace it would otherwise accumulate every run
        and count against the byte cap until the agent's own writes are refused, so
        the flush strips the reserved prefix - the agent's file is kept, the spill
        is not.
        """
        row = _row()
        monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=None))
        monkeypatch.setattr(workspace_repo, "create", AsyncMock(return_value=row))
        saved = AsyncMock(return_value=row)
        monkeypatch.setattr(workspace_repo, "save_files", saved)
        mock_db_session.get = AsyncMock(return_value=row)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(
            _spec(session_scope="user"), ctx=_ctx(), identity=_identity()
        )
        assert workspace is not None
        await workspace.workspace.write_text("/report.md", "the agent's own work")
        store = WorkspaceOverflowStore(workspace.workspace)
        await store.write("run-1/call-1.0", b"y" * 5_000)

        await service.close(workspace)

        persisted = saved.await_args.kwargs["files"]
        assert "/report.md" in persisted
        assert not [
            path for path in persisted if path.lstrip("/").startswith(f"{OVERFLOW_PREFIX}/")
        ]

    async def test_a_parked_run_keeps_its_spills_for_the_run_that_resumes_it(
        self, monkeypatch, mock_db_session
    ):
        """A run parked on an approval resumes from a history that names its
        spills; stripped at the park, the resumed run read handles to nothing."""
        row = _row()
        monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=None))
        monkeypatch.setattr(workspace_repo, "create", AsyncMock(return_value=row))
        saved = AsyncMock(return_value=row)
        monkeypatch.setattr(workspace_repo, "save_files", saved)
        mock_db_session.get = AsyncMock(return_value=row)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(
            _spec(session_scope="user"), ctx=_ctx(), identity=_identity()
        )
        assert workspace is not None
        handle = await WorkspaceOverflowStore(workspace.workspace).write(
            "run-1/call-1.0", b"y" * 50
        )

        await service.close(workspace, keep_spills=True)

        assert handle in saved.await_args.kwargs["files"]

    async def test_a_flush_overtaken_by_another_run_keeps_what_that_run_stored(
        self, monkeypatch, mock_db_session, caplog
    ):
        """Stored whole, the second flush erased what the first had written in
        between - two teammates in a project, two users of an `agent`-scoped
        workspace. Only what this run changed is laid over the stored document."""
        opened = _row(version=4, files={"/shared.txt": {"content": ["v1"]}})
        monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=opened))
        monkeypatch.setattr(workspace_repo, "touch", AsyncMock(return_value=opened))
        saved = AsyncMock(return_value=opened)
        monkeypatch.setattr(workspace_repo, "save_files", saved)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(
            _spec(session_scope="agent"), ctx=_ctx(), identity=_identity()
        )
        assert workspace is not None
        await workspace.workspace.write_text("/mine.txt", "this run's work")
        # Somebody else finished in between, with a file this run never saw.
        overtaken = _row(
            version=5,
            files={"/shared.txt": {"content": ["v1"]}, "/theirs.txt": {"content": ["kept"]}},
        )
        mock_db_session.get = AsyncMock(return_value=overtaken)

        with caplog.at_level(logging.WARNING):
            await service.close(workspace)

        stored = saved.await_args.kwargs["files"]
        assert set(stored) == {"/mine.txt", "/shared.txt", "/theirs.txt"}
        assert stored["/theirs.txt"] == {"content": ["kept"]}
        assert not [r for r in caplog.records if r.message == "workspace_flush_conflict"]

    async def test_a_path_both_runs_changed_is_this_runs_and_named(
        self, monkeypatch, mock_db_session, caplog
    ):
        opened = _row(
            version=4,
            files={
                "/plan.md": {
                    "content": ["v1"],
                    "created_at": "2026-10-18T00:00:00Z",
                    "modified_at": "2026-10-18T00:00:00Z",
                },
                "/old.txt": {
                    "content": ["x"],
                    "created_at": "2026-10-18T00:00:00Z",
                    "modified_at": "2026-10-18T00:00:00Z",
                },
            },
        )
        monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=opened))
        monkeypatch.setattr(workspace_repo, "touch", AsyncMock(return_value=opened))
        saved = AsyncMock(return_value=opened)
        monkeypatch.setattr(workspace_repo, "save_files", saved)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(
            _spec(session_scope="agent"), ctx=_ctx(), identity=_identity()
        )
        assert workspace is not None
        await workspace.workspace.write_text("/plan.md", "mine")
        await workspace.workspace.remove("/old.txt")
        mock_db_session.get = AsyncMock(
            return_value=_row(
                version=5,
                files={
                    "/plan.md": {
                        "content": ["theirs"],
                        "created_at": "2026-10-18T00:00:00Z",
                        "modified_at": "2026-10-18T00:00:00Z",
                    },
                    "/old.txt": {
                        "content": ["x"],
                        "created_at": "2026-10-18T00:00:00Z",
                        "modified_at": "2026-10-18T00:00:00Z",
                    },
                },
            )
        )

        with caplog.at_level(logging.WARNING):
            await service.close(workspace)

        stored = saved.await_args.kwargs["files"]
        # The later write wins where both wrote; a removal this run made holds.
        assert set(stored) == {"/plan.md"} and stored["/plan.md"]["content"] == ["mine"]
        [record] = [r for r in caplog.records if r.message == "workspace_flush_conflict"]
        assert (record.opened_version, record.found_version) == (4, 5)
        assert record.paths_overwritten == ["/plan.md"]
        assert record.scope == "agent"

    async def test_an_uncontested_flush_says_nothing(self, monkeypatch, mock_db_session, caplog):
        """The log is for the race, so an ordinary turn must not produce one -
        otherwise the line means nothing when it matters."""
        row = _row(version=4)
        monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "touch", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "save_files", AsyncMock(return_value=row))
        mock_db_session.get = AsyncMock(return_value=_row(version=4))
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(), ctx=_ctx(), identity=_identity())
        assert workspace is not None
        await workspace.workspace.write_text("/mine.txt", "work")

        with caplog.at_level(logging.WARNING):
            await service.close(workspace)

        assert not [r for r in caplog.records if r.message == "workspace_flush_conflict"]

    async def test_the_committed_row_is_read_rather_than_the_one_already_loaded(
        self, monkeypatch, mock_db_session
    ):
        """`populate_existing`, or the identity map answers with the row as it was
        at `open` and another session's commit is invisible by construction."""
        row = _row(version=1)
        monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "touch", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "save_files", AsyncMock(return_value=row))
        mock_db_session.get = AsyncMock(return_value=row)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(), ctx=_ctx(), identity=_identity())
        assert workspace.document is not None
        workspace.document.write_bytes("/workspace/out.txt", b"written")
        await service.close(workspace)

        assert mock_db_session.get.await_args.kwargs["populate_existing"] is True
        # Held to the commit, so a second flush waits and merges onto this one.
        assert mock_db_session.get.await_args.kwargs["with_for_update"] == {"key_share": True}

    async def test_a_turn_that_wrote_nothing_stores_nothing(self, monkeypatch, mock_db_session):
        """Storing it anyway rewrote the whole column, and its WAL, every message."""
        row = _row(version=1)
        monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "touch", AsyncMock(return_value=row))
        saved = AsyncMock(return_value=row)
        used = AsyncMock()
        monkeypatch.setattr(workspace_repo, "save_files", saved)
        monkeypatch.setattr(workspace_repo, "mark_used", used)
        mock_db_session.get = AsyncMock(return_value=row)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(), ctx=_ctx(), identity=_identity())
        await service.close(workspace)

        saved.assert_not_awaited()
        # Not even read back: that alone loads the whole document.
        mock_db_session.get.assert_not_awaited()
        used.assert_awaited_once_with(mock_db_session, workspace_id=row.id)

    @pytest.mark.parametrize(
        ("rewrite", "stored"),
        [
            # A skill written again with the same text: only `modified_at` moved.
            (b"same", False),
            (b"different", True),
            (b"\xff\xfe", True),
        ],
    )
    async def test_a_rewrite_counts_only_when_the_content_changed(
        self, monkeypatch, mock_db_session, rewrite, stored
    ):
        original = StateBackend()
        original.write_bytes("/workspace/skills/a/SKILL.md", b"same")
        # And a file nobody touched, which is compared by identity alone.
        original.write_bytes("/workspace/notes.md", b"untouched")
        row = _row(version=1)
        row.files = dict(original.files)
        row.directories = sorted(original.directories)
        monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "touch", AsyncMock(return_value=row))
        saved = AsyncMock(return_value=row)
        monkeypatch.setattr(workspace_repo, "save_files", saved)
        monkeypatch.setattr(workspace_repo, "mark_used", AsyncMock())
        mock_db_session.get = AsyncMock(return_value=row)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(), ctx=_ctx(), identity=_identity())
        assert workspace.document is not None
        workspace.document.write_bytes("/workspace/skills/a/SKILL.md", rewrite)
        await service.close(workspace)

        assert saved.await_count == (1 if stored else 0)

    async def test_a_removed_file_is_a_change(self, monkeypatch, mock_db_session):
        original = StateBackend()
        original.write_bytes("/workspace/gone.txt", b"bye")
        row = _row(version=1)
        row.files = dict(original.files)
        row.directories = sorted(original.directories)
        monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "touch", AsyncMock(return_value=row))
        saved = AsyncMock(return_value=row)
        monkeypatch.setattr(workspace_repo, "save_files", saved)
        mock_db_session.get = AsyncMock(return_value=row)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(), ctx=_ctx(), identity=_identity())
        assert workspace.document is not None
        workspace.document.remove("/workspace/gone.txt")
        await service.close(workspace)

        saved.assert_awaited_once()

    async def test_the_skills_tree_from_before_the_move_is_not_persisted_again(
        self, monkeypatch, mock_db_session
    ):
        """A workspace created before skills moved inside it holds them under
        `/skills`, and the next run writes a whole second copy under
        `/workspace/skills`. Persisting both doubles the skill footprint against
        `SANDBOX_STATE_MAX_BYTES` and can start refusing the agent's own writes,
        so the legacy tree is dropped at flush the way a spill is."""
        row = _row()
        monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "touch", AsyncMock(return_value=row))
        saved = AsyncMock(return_value=row)
        monkeypatch.setattr(workspace_repo, "save_files", saved)
        mock_db_session.get = AsyncMock(return_value=row)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(), ctx=_ctx(), identity=_identity())
        assert workspace is not None
        await workspace.workspace.write_text(
            "/skills/refunds/SKILL.md", "the copy from before the move"
        )
        await workspace.workspace.write_text(
            "/workspace/skills/refunds/SKILL.md", "the one this run wrote"
        )
        await workspace.workspace.write_text("/report.csv", "the agent's own work")
        await service.close(workspace)

        kept = saved.await_args.kwargs["files"]
        assert sorted(kept) == ["/report.csv", "/workspace/skills/refunds/SKILL.md"]

    async def test_a_run_scoped_state_workspace_is_not_stored(self, monkeypatch, mock_db_session):
        """It has no row by design, so there is nowhere for it to persist to -
        which is exactly what "a fresh workspace every turn" means."""
        saved = AsyncMock()
        monkeypatch.setattr(workspace_repo, "save_files", saved)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(session_scope="run"), ctx=_ctx(), identity=_identity())
        assert workspace is not None
        await workspace.workspace.write_text("/scratch.txt", "gone after this")
        await service.close(workspace)

        saved.assert_not_called()

    async def test_a_conversation_deleted_mid_run_loses_its_files(
        self, monkeypatch, mock_db_session
    ):
        """The files belonged to it; keeping them would outlive the thread."""
        row = _row()
        monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=None))
        monkeypatch.setattr(workspace_repo, "create", AsyncMock(return_value=row))
        saved = AsyncMock()
        monkeypatch.setattr(workspace_repo, "save_files", saved)
        mock_db_session.get = AsyncMock(return_value=None)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(), ctx=_ctx(), identity=_identity())
        await service.close(workspace)

        saved.assert_not_called()

    async def test_a_storage_failure_does_not_replace_the_run_s_own_outcome(
        self, monkeypatch, mock_db_session
    ):
        """`close` runs in the same `finally` that records what the run cost."""
        row = _row()
        monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=None))
        monkeypatch.setattr(workspace_repo, "create", AsyncMock(return_value=row))
        monkeypatch.setattr(
            workspace_repo, "save_files", AsyncMock(side_effect=RuntimeError("database gone"))
        )
        mock_db_session.get = AsyncMock(return_value=row)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(), ctx=_ctx(), identity=_identity())
        # A change to store, or the flush is skipped and never reaches the failure.
        assert workspace is not None and workspace.document is not None
        workspace.document.write_bytes("/workspace/out.txt", b"kept")

        await service.close(workspace)

    async def test_a_scope_this_run_cannot_key_is_refused_by_name(self, mock_db_session):
        service = SandboxWorkspaceService(mock_db_session)

        with pytest.raises(BadRequestError) as exc:
            await service.open(
                _spec(session_scope="user"), ctx=_ctx(), identity=_identity(user_id=None)
            )

        assert "no signed-in user" in exc.value.message

    async def test_a_connection_that_no_longer_resolves_is_refused_where_it_is_read(
        self, monkeypatch, mock_db_session
    ):
        """A spec valid at publish can stop being valid: a host is retired, a key
        is rotated out of the vault. The refusal has to name which, because the
        reader here is a user in a conversation and the fix is elsewhere."""
        _serve(monkeypatch, BadRequestError(message="The sandbox connection 'Big box' is gone"))
        service = SandboxWorkspaceService(mock_db_session)

        with pytest.raises(BadRequestError) as exc:
            await service.open(_spec(backend="service"), ctx=_ctx(), identity=_identity())

        assert "Big box" in exc.value.message


def _no_conversations(monkeypatch) -> None:
    """No titles and no counts, for a listing test that is about something else."""
    from app.repositories import conversation as conversation_repo

    monkeypatch.setattr(conversation_repo, "titles_for", AsyncMock(return_value={}))
    monkeypatch.setattr(conversation_repo, "count_by_agent", AsyncMock(return_value={}))


def _member_ctx() -> AuthContext:
    """A caller who holds no `connections:manage`, which is most people."""
    return AuthContext(user_id=uuid4(), organization_id=uuid4(), role=OrgRoleName.MEMBER)


def _row(**overrides: object):
    from app.db.models.agent_workspace import AgentWorkspace

    row = AgentWorkspace(
        id=uuid4(),
        organization_id=uuid4(),
        agent_id=uuid4(),
        scope="conversation",
        scope_key="sc-deadbeef-cafe",
        backend="state",
        files=None,
        bytes_total=0,
        version=0,
    )
    for name, value in overrides.items():
        setattr(row, name, value)
    return row


class TestWorkspacesAreScopedToTheirReader:
    """Who sees which workspace, and why the route carries no gate.

    The gate this replaced refused a member outright, which made a listing of a
    person's *own* files an operator screen. The narrowing moved into the query, so
    what is worth proving here is that it is applied - to the listing, and to a
    workspace fetched by id, where a hidden row served by id is not access control
    at all.
    """

    async def test_an_operator_sees_the_organizations_workspaces(
        self, monkeypatch, mock_db_session
    ):
        from app.repositories import agent as agent_repo

        listed = AsyncMock(return_value=[])
        monkeypatch.setattr(workspace_repo, "list_for_reader", listed)
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))

        await SandboxWorkspaceService(mock_db_session).visible_to(_ctx())

        assert listed.await_args.kwargs["see_all"] is True

    async def test_a_member_sees_only_what_they_are_part_of(self, monkeypatch, mock_db_session):
        """Their own user-scoped files, their own conversations, and the shared
        workspace of an agent they have talked to - not the organization's."""
        from app.repositories import agent as agent_repo

        listed = AsyncMock(return_value=[])
        monkeypatch.setattr(workspace_repo, "list_for_reader", listed)
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        ctx = _member_ctx()

        await SandboxWorkspaceService(mock_db_session).visible_to(ctx)

        assert listed.await_args.kwargs == {
            "organization_id": ctx.organization_id,
            "user_id": ctx.user_id,
            "see_all": False,
        }

    async def test_a_member_reading_a_workspace_they_cannot_see_is_told_it_is_missing(
        self, monkeypatch, mock_db_session
    ):
        """Not "forbidden": an id must not be usable to find out which workspaces
        exist in a colleague's conversation."""
        row = _row()
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[]))

        with pytest.raises(NotFoundError):
            await SandboxWorkspaceService(mock_db_session).files_of(_member_ctx(), row.id)

    async def test_a_member_reading_their_own_workspace_gets_it(self, monkeypatch, mock_db_session):
        row = _row(files={})
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))

        found, _entries = await SandboxWorkspaceService(mock_db_session).files_of(
            _member_ctx(), row.id
        )

        assert found is row

    async def test_an_operator_is_not_asked_a_second_question(self, monkeypatch, mock_db_session):
        """`connections:manage` already answers it, and the visibility query is the
        expensive half."""
        row = _row(files={})
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))
        listed = AsyncMock(return_value=[])
        monkeypatch.setattr(workspace_repo, "list_for_reader", listed)

        await SandboxWorkspaceService(mock_db_session).files_of(_ctx(), row.id)

        listed.assert_not_called()

    @pytest.mark.security
    async def test_a_projects_workspace_is_not_read_by_id_even_by_an_operator(
        self, monkeypatch, mock_db_session
    ):
        """A project's files are read through the project, whose sharing decides
        who may; `connections:manage` is not a way around it."""
        row = _row(files={}, scope="project", project_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        with pytest.raises(NotFoundError):
            await SandboxWorkspaceService(mock_db_session).files_of(_ctx(), row.id)


class TestListingAStoredWorkspace:
    """What "what the agent is keeping" has to include.

    `glob_info("**/*")` does not match a name beginning with a dot, so every listing
    on this branch quietly omitted `.env` and `.gitignore` while `read` served them.
    A listing that claims to be the whole workspace cannot drop a class of filename.
    """

    def test_a_dotfile_is_listed(self):
        from app.services.sandbox_workspace import stored_entries

        stored = StateBackend()
        stored.write_bytes("/.env", b"A=1")
        stored.write_bytes("/notes.md", b"x")

        assert [str(entry["path"]) for entry in stored_entries(dict(stored.files))] == [
            "/.env",
            "/notes.md",
        ]

    def test_a_dotfile_in_a_subdirectory_is_listed_too(self):
        from app.services.sandbox_workspace import stored_entries

        stored = StateBackend()
        stored.write_bytes("/workspace/skills/refunds/.keep", b"")

        assert [str(entry["path"]) for entry in stored_entries(dict(stored.files))] == [
            "/workspace/skills/refunds/.keep"
        ]

    def test_nothing_is_listed_twice_when_both_patterns_match(self):
        from app.services.sandbox_workspace import stored_entries

        stored = StateBackend()
        stored.write_bytes("/report.csv", b"a,b")

        assert len(stored_entries(dict(stored.files))) == 1

    def test_a_file_inside_a_dot_directory_stays_out(self):
        """The one omission worth keeping: an agent that ran `git init` would
        otherwise fill the panel with object files nobody asked to see."""
        from app.services.sandbox_workspace import stored_entries

        stored = StateBackend()
        stored.write_bytes("/.git/config", b"[core]")
        stored.write_bytes("/notes.md", b"x")

        assert [str(entry["path"]) for entry in stored_entries(dict(stored.files))] == ["/notes.md"]

    def test_a_stored_file_reports_when_it_was_modified(self):
        """The viewer's header reads `modified 2 minutes ago` only if the listing
        carries a time; a stored workspace records one on every write (#500)."""
        from app.services.sandbox_workspace import stored_entries

        stored = StateBackend()
        stored.write_bytes("/report.md", b"# findings")

        (entry,) = stored_entries(dict(stored.files))

        assert entry.get("modified_at") == stored.files["/report.md"]["modified_at"]


class TestServingAFileAsBytes:
    """Downloads and image previews, and why text is not enough.

    A chart is the commonest thing a workspace holds that nobody can read as a
    string, and a PNG decoded as UTF-8 and re-encoded is a corrupt PNG that
    downloads successfully - the worst of the three outcomes.

    Both backends serve any file now. A container-backed one used to serve text and
    refuse the rest by suffix, because `WorkspaceArchive` could only `read` - which
    left the backend you would use for real work as the one whose outputs could not
    be fetched. `read_bytes` arrived in pydantic-ai-backend 0.2.25 and the
    allowlist went with it.
    """

    async def test_a_stored_file_comes_back_as_the_bytes_it_was_written_as(
        self, monkeypatch, mock_db_session
    ):
        stored = StateBackend()
        stored.write_bytes("/report.csv", b"month,total")
        row = _row(files=dict(stored.files))
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        data = await SandboxWorkspaceService(mock_db_session).read_bytes_of(
            _ctx(), row.id, path="/report.csv"
        )

        assert data == b"month,total"

    async def test_a_path_that_is_not_there_is_missing_rather_than_empty(
        self, monkeypatch, mock_db_session
    ):
        row = _row(files={})
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        with pytest.raises(NotFoundError):
            await SandboxWorkspaceService(mock_db_session).read_bytes_of(
                _ctx(), row.id, path="/nope.png"
            )

    async def test_a_text_file_on_a_container_host_is_served(self, monkeypatch, mock_db_session):
        from pydantic_ai_backends import remote as remote_module

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                return []

            def read_bytes(self, session_id, path):
                return b"print(1)"

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        data = await SandboxWorkspaceService(mock_db_session).read_bytes_of(
            _ctx(), row.id, path="/run.py"
        )

        assert data == b"print(1)"

    async def test_a_binary_on_a_container_host_is_served_byte_for_byte(
        self, monkeypatch, mock_db_session
    ):
        """This used to be a refusal, and the refusal was the honest answer at the
        time: the archive read text only, so a PNG could be mangled or refused and
        refusing was better. It can be read now, and the bytes have to survive
        exactly - a chart that arrives one byte different is a chart that will not
        open."""
        from pydantic_ai_backends import remote as remote_module

        png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                return []

            def read_bytes(self, session_id, path):
                return png

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        data = await SandboxWorkspaceService(mock_db_session).read_bytes_of(
            _ctx(), row.id, path="/chart.png"
        )

        assert data == png

    async def test_reading_one_file_draws_no_thumbnails(self, monkeypatch, mock_db_session):
        """Tiles are for a listing somebody looks at. The read paths shared the
        listing that draws them, so opening one file on a container host read and
        decoded up to a budget of images first - and an image, twice."""
        from pydantic_ai_backends import remote as remote_module

        png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        reads: list[str] = []

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                return [
                    {"path": "/a.png", "size": len(png), "is_dir": False},
                    {"path": "/b.png", "size": len(png), "is_dir": False},
                    {"path": "/c.png", "size": len(png), "is_dir": False},
                ]

            def read_bytes(self, session_id, path):
                reads.append(path)
                return png

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        await SandboxWorkspaceService(mock_db_session).read_bytes_of(_ctx(), row.id, path="/b.png")

        assert reads == ["/b.png"]

    async def test_a_text_file_a_container_host_does_not_have_is_missing(
        self, monkeypatch, mock_db_session
    ):
        row = _row(backend="service", session_id="dc-1", connection_id=None)
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        with pytest.raises(NotFoundError):
            await SandboxWorkspaceService(mock_db_session).read_bytes_of(
                _ctx(), row.id, path="/run.py"
            )

    async def test_a_workspace_that_is_not_this_callers_is_missing(
        self, monkeypatch, mock_db_session
    ):
        """The same predicate the listing applies - a download must not be the way
        around it."""
        row = _row(files={})
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[]))

        with pytest.raises(NotFoundError):
            await SandboxWorkspaceService(mock_db_session).read_bytes_of(
                _member_ctx(), row.id, path="/a.txt"
            )

    async def test_a_path_the_listing_does_not_have_is_missing_rather_than_a_refusal(
        self, monkeypatch, mock_db_session
    ):
        """A container-backed host raises the same way for "no such file" as for
        "this host cannot be read", so the listing answers first - 400 is the wrong
        reply to a typo in a path."""
        from pydantic_ai_backends import remote as remote_module

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                return [{"path": "/run.py", "size": 8, "is_dir": False}]

            def read(self, session_id, path):
                raise AssertionError("the listing should have answered first")

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        with pytest.raises(NotFoundError):
            await SandboxWorkspaceService(mock_db_session).read_bytes_of(
                _ctx(), row.id, path="/typo.py"
            )

    async def test_a_listing_that_could_not_be_read_does_not_claim_a_file_is_missing(
        self, monkeypatch, mock_db_session
    ):
        """It knows nothing, and "no such file" on the strength of a failed listing
        is a confident wrong answer."""
        from pydantic_ai_backends import remote as remote_module

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                raise RuntimeError("This service keeps no workspaces on disk.")

            def read(self, session_id, path):
                raise RuntimeError("This service keeps no workspaces on disk.")

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        with pytest.raises(BadRequestError) as refused:
            await SandboxWorkspaceService(mock_db_session).read_bytes_of(
                _ctx(), row.id, path="/run.py"
            )

        assert "could not be read" in refused.value.message

    async def test_a_dotfile_is_readable_even_though_no_pattern_lists_it(
        self, monkeypatch, mock_db_session
    ):
        """`glob_info("**/*")` does not match a leading dot, so using a *listing* as
        an existence oracle answered "no such file" for a file that reads fine. A
        stored workspace has a real oracle - `exists` - and that is what decides."""
        stored = StateBackend()
        stored.write_bytes("/.env", b"OPENAI_API_KEY=sk-x")
        row = _row(files=dict(stored.files))
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        data = await SandboxWorkspaceService(mock_db_session).read_bytes_of(
            _ctx(), row.id, path="/.env"
        )

        assert data == b"OPENAI_API_KEY=sk-x"

    async def test_a_file_with_no_suffix_is_served_like_any_other(
        self, monkeypatch, mock_db_session
    ):
        """There is no suffix allowlist any more, and this is the case that made it
        worth deleting rather than extending: `Makefile`, `Dockerfile` and `LICENSE`
        were all refused as "not text", and guessing wrong was silent."""
        from pydantic_ai_backends import remote as remote_module

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                return []

            def read_bytes(self, session_id, path):
                return b"all:\n\tpytest -q\n"

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        data = await SandboxWorkspaceService(mock_db_session).read_bytes_of(
            _ctx(), row.id, path="/Makefile"
        )

        assert data.startswith(b"all:")


def _hosted(
    monkeypatch: pytest.MonkeyPatch,
    listed: list[str],
    *,
    truncated: bool = False,
    holds: dict[str, bytes] | None = None,
) -> list[str]:
    """A container host listing `listed`, holding `holds`, and the paths it was read at."""
    from pydantic_ai_backends import remote as remote_module

    reads: list[str] = []
    files = holds or {}

    class _Archive(_ClosesItsClient):
        def __init__(self, url, token="", timeout=None):
            pass

        def tree(self, session_id, path=".", *, max_depth, max_entries):
            entries = [
                cast(FileInfo, {"path": name, "size": 1, "is_dir": False}) for name in listed
            ]
            return WorkspaceTree(entries=entries, truncated=truncated)

        def read_bytes(self, session_id, path):
            reads.append(path)
            if path not in files:
                raise WorkspaceArchiveError('{"detail":"No such file"}', 404)
            return files[path]

    monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
    _serve(monkeypatch, _resolved())
    return reads


class TestReadingAFileUnderAnotherSpelling:
    """A card names its file as the agent's workspace resolved it, the host lists it
    relative to its root, and the two must reach the same file.

    `present_file` answers `/workspace/report.pdf` where the host lists
    `report.pdf`. Compared exactly, Download was refused "No such file" until the
    console happened to hold a listing that had the file and sent the listing's
    spelling instead - which is why a page reload fixed it.
    """

    async def test_a_presented_path_is_read_under_the_listings_spelling(
        self, monkeypatch, mock_db_session
    ):
        reads = _hosted(monkeypatch, ["report.pdf"], holds={"report.pdf": b"%PDF"})
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        data = await SandboxWorkspaceService(mock_db_session).read_bytes_of(
            _ctx(), row.id, path="/workspace/report.pdf"
        )

        assert data == b"%PDF"
        assert reads == ["report.pdf"]

    async def test_a_leading_dot_slash_reaches_the_same_file(self, monkeypatch, mock_db_session):
        reads = _hosted(monkeypatch, ["out/q3.xlsx"], holds={"out/q3.xlsx": b"PK"})
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        data = await SandboxWorkspaceService(mock_db_session).read_bytes_of(
            _ctx(), row.id, path="./out/q3.xlsx"
        )

        assert data == b"PK"
        assert reads == ["out/q3.xlsx"]

    async def test_an_exact_match_wins_over_one_below_the_mount(self, monkeypatch, mock_db_session):
        """A folder the agent itself named `workspace` is a different file."""
        reads = _hosted(
            monkeypatch,
            ["q3.xlsx", "workspace/q3.xlsx"],
            holds={"q3.xlsx": b"root", "workspace/q3.xlsx": b"nested"},
        )
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        data = await SandboxWorkspaceService(mock_db_session).read_bytes_of(
            _ctx(), row.id, path="workspace/q3.xlsx"
        )

        assert data == b"nested"
        assert reads == ["workspace/q3.xlsx"]

    async def test_a_projects_files_have_no_mount_to_strip(self, monkeypatch, mock_db_session):
        """A project's paths are relative to the project, as the console matches them:
        `workspace/q3.xlsx` there is a folder somebody made."""
        reads = _hosted(monkeypatch, ["q3.xlsx"], holds={"q3.xlsx": b"PK"})
        row = _row(
            backend="service",
            session_id="dc-1",
            connection_id=uuid4(),
            scope="project",
            project_id=uuid4(),
        )
        monkeypatch.setattr(workspace_repo, "get_for_project", AsyncMock(return_value=row))

        with pytest.raises(NotFoundError):
            await SandboxWorkspaceService(mock_db_session).project_bytes(
                _ctx(), SimpleNamespace(id=row.project_id), path="workspace/q3.xlsx"
            )

        assert reads == []

    async def test_a_presented_text_file_opens_under_the_listings_spelling(
        self, monkeypatch, mock_db_session
    ):
        """Open reads text through `/file`, which made the same exact comparison."""
        reads = _hosted(monkeypatch, ["brief.html"], holds={"brief.html": b"<h1>Q3</h1>"})
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        text = await SandboxWorkspaceService(mock_db_session).read_file_of(
            _ctx(), row.id, path="/workspace/brief.html"
        )

        assert text == "<h1>Q3</h1>"
        assert reads == ["brief.html"]


class TestReadingPastATruncatedListing:
    """A listing stops at a depth and a count, and the host's tree marks it truncated
    when it does - a Playwright cache alone takes a workspace past six levels. A file
    the listing never reached was refused "No such file" while the host held it."""

    async def test_a_file_past_the_listings_bound_is_read_from_the_host(
        self, monkeypatch, mock_db_session
    ):
        deep = "a/b/c/d/e/f/report.pdf"
        reads = _hosted(monkeypatch, ["notes.md"], truncated=True, holds={deep: b"%PDF"})
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        data = await SandboxWorkspaceService(mock_db_session).read_bytes_of(
            _ctx(), row.id, path=deep
        )

        assert data == b"%PDF"
        assert reads == [deep]

    async def test_the_hosts_404_is_a_missing_file_rather_than_a_refusal(
        self, monkeypatch, mock_db_session
    ):
        _hosted(monkeypatch, ["notes.md"], truncated=True)
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        with pytest.raises(NotFoundError):
            await SandboxWorkspaceService(mock_db_session).read_bytes_of(
                _ctx(), row.id, path="gone.pdf"
            )

    async def test_the_text_route_answers_none_for_the_hosts_404(
        self, monkeypatch, mock_db_session
    ):
        _hosted(monkeypatch, ["notes.md"], truncated=True)
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        text = await SandboxWorkspaceService(mock_db_session).read_file_of(
            _ctx(), row.id, path="gone.md"
        )

        assert text is None

    async def test_a_listed_file_the_host_lost_is_still_a_refusal(
        self, monkeypatch, mock_db_session
    ):
        """Only an unlisted path takes the host's 404 as "missing": for a listed one
        the listing already said it exists, and the old answer stands."""
        _hosted(monkeypatch, ["notes.md"], truncated=True)
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        with pytest.raises(BadRequestError):
            await SandboxWorkspaceService(mock_db_session).read_bytes_of(
                _ctx(), row.id, path="notes.md"
            )


class TestAListingThatKnowsNothingHidesNothing:
    """The listing is what keeps the platform's folders out of reach of a read. When
    it is cut short or empty it cannot say a path is absent, so a hidden path is
    refused before the host is asked - in every spelling the host resolves to it."""

    @pytest.mark.parametrize(
        "path",
        [
            "skills/p/SKILL.md",
            "./skills/p/SKILL.md",
            "/workspace/skills/p/SKILL.md",
            "/workspace/./skills/p/SKILL.md",
            "//workspace//skills/p/SKILL.md",
            ".agenticos/coding-agent/t.events",
            "/workspace/.agenticos/coding-agent/t.events",
            ".git/config",
            "app/node_modules/x/index.js",
        ],
    )
    @pytest.mark.parametrize("listed", [["notes.md"], []])
    async def test_a_hidden_path_is_refused_without_asking_the_host(
        self, monkeypatch, mock_db_session, path, listed
    ):
        reads = _hosted(monkeypatch, listed, truncated=True, holds={path: b"secret"})
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        with pytest.raises(NotFoundError):
            await SandboxWorkspaceService(mock_db_session).read_bytes_of(_ctx(), row.id, path=path)

        assert reads == []

    async def test_a_projects_hidden_folder_is_refused_too(self, monkeypatch, mock_db_session):
        reads = _hosted(monkeypatch, ["notes.md"], truncated=True)
        row = _row(
            backend="service",
            session_id="dc-1",
            connection_id=uuid4(),
            scope="project",
            project_id=uuid4(),
        )
        monkeypatch.setattr(workspace_repo, "get_for_project", AsyncMock(return_value=row))

        with pytest.raises(NotFoundError):
            await SandboxWorkspaceService(mock_db_session).project_bytes(
                _ctx(), SimpleNamespace(id=row.project_id), path="/.agenticos/spill/out.txt"
            )

        assert reads == []


class TestAnAgentsMountPathReadsTheRootFile:
    """`present_file` stores `/workspace/q3.xlsx`, which the sandbox reads as `q3.xlsx`.
    A folder the agent named `workspace` holding its own `q3.xlsx` is another file."""

    async def test_the_mount_path_is_the_root_file(self, monkeypatch, mock_db_session):
        reads = _hosted(
            monkeypatch,
            ["workspace/q3.xlsx", "q3.xlsx"],
            holds={"q3.xlsx": b"root", "workspace/q3.xlsx": b"nested"},
        )
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        data = await SandboxWorkspaceService(mock_db_session).read_bytes_of(
            _ctx(), row.id, path="/workspace/q3.xlsx"
        )

        assert data == b"root"
        assert reads == ["q3.xlsx"]

    async def test_the_nested_file_is_reached_under_the_mount_twice(
        self, monkeypatch, mock_db_session
    ):
        reads = _hosted(
            monkeypatch,
            ["q3.xlsx", "workspace/q3.xlsx"],
            holds={"q3.xlsx": b"root", "workspace/q3.xlsx": b"nested"},
        )
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        data = await SandboxWorkspaceService(mock_db_session).read_bytes_of(
            _ctx(), row.id, path="/workspace/workspace/q3.xlsx"
        )

        assert data == b"nested"
        assert reads == ["workspace/q3.xlsx"]


class TestServingAConversationsFileAsBytes:
    """The same bytes, addressed through the chat rather than the workspace row.

    Both entry points exist because they admit different callers: this one is reached
    after the conversation has been fetched, which somebody the chat was *shared*
    with passes, and `read_bytes_of` matches the workspaces a caller owns. Everything
    after the address is shared, so a file that downloads from the Workspaces screen
    cannot be refused in the chat panel.
    """

    async def test_the_bytes_come_back(self, monkeypatch, mock_db_session):
        stored = StateBackend()
        stored.write_bytes("/report.csv", b"month,total")
        row = _row(files=dict(stored.files))
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        data = await SandboxWorkspaceService(mock_db_session).read_bytes(
            _ctx(), conversation_id=uuid4(), path="/report.csv"
        )

        assert data == b"month,total"

    async def test_a_chat_with_no_workspace_is_missing_rather_than_empty_bytes(
        self, monkeypatch, mock_db_session
    ):
        """An empty body would be indistinguishable from a file the agent wrote and
        left empty."""
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[]))
        # Not in a project either, so there is no project's to fall back on.
        mock_db_session.scalar = AsyncMock(return_value=None)

        with pytest.raises(NotFoundError):
            await SandboxWorkspaceService(mock_db_session).read_bytes(
                _ctx(), conversation_id=uuid4(), path="/report.csv"
            )

    async def test_a_container_binary_is_served_this_way_too(self, monkeypatch, mock_db_session):
        """The shared half is shared, so a chart that downloads from the Workspaces
        screen cannot be refused in the chat panel. This used to assert the refusal
        both ways; now it asserts the file, both ways."""
        from pydantic_ai_backends import remote as remote_module

        png = b"\x89PNG\r\n\x1a\n"

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                return []

            def read_bytes(self, session_id, path):
                return png

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        data = await SandboxWorkspaceService(mock_db_session).read_bytes(
            _ctx(), conversation_id=uuid4(), path="/chart.png"
        )

        assert data == png


async def _unzipped(folder) -> dict[str, bytes]:
    import io
    import zipfile

    data = b"".join([chunk async for chunk in folder.chunks])
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


class TestDownloadingAFolderAsAZip:
    """A folder of a conversation's workspace, out as one `.zip` (#2479)."""

    async def test_a_stored_folder_comes_back_as_the_same_tree(self, monkeypatch, mock_db_session):
        stored = StateBackend()
        stored.write_bytes("/uploads/ab12-repo/src/app.py", b"print(1)")
        stored.write_bytes("/uploads/ab12-repo/README.md", b"# repo")
        stored.write_bytes("/uploads/ab12-repo/node_modules/x.js", b"tooling")
        stored.write_bytes("/notes.txt", b"elsewhere")
        row = _row(files=dict(stored.files))
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        folder = await SandboxWorkspaceService(mock_db_session).folder_zip(
            _ctx(), conversation_id=uuid4(), folder="/uploads/ab12-repo"
        )

        assert folder.name == "ab12-repo.zip"
        assert await _unzipped(folder) == {
            "ab12-repo/": b"",
            "ab12-repo/src/app.py": b"print(1)",
            "ab12-repo/README.md": b"# repo",
        }

    async def test_a_stored_empty_folder_round_trips(self, monkeypatch, mock_db_session):
        """An archive's empty folder is unpacked and shown, so it comes back out."""
        stored = StateBackend()
        stored.write_bytes("/uploads/repo/a.py", b"a")
        row = _row(
            files=dict(stored.files),
            directories=["/uploads/repo/empty", "/uploads/repo/node_modules"],
        )
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))
        service = SandboxWorkspaceService(mock_db_session)

        whole = await service.folder_zip(_ctx(), conversation_id=uuid4(), folder="uploads/repo")
        empty = await service.folder_zip(
            _ctx(), conversation_id=uuid4(), folder="/uploads/repo/empty"
        )

        assert await _unzipped(whole) == {"repo/": b"", "repo/a.py": b"a", "repo/empty/": b""}
        assert empty.name == "empty.zip"
        assert await _unzipped(empty) == {"empty/": b""}

    @pytest.mark.parametrize("folder", ["missing", "uploads/repo/node_modules"])
    async def test_a_stored_folder_not_shown_is_not_found(
        self, monkeypatch, mock_db_session, folder
    ):
        row = _row(files={}, directories=["/uploads/repo/node_modules"])
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        with pytest.raises(NotFoundError):
            await SandboxWorkspaceService(mock_db_session).folder_zip(
                _ctx(), conversation_id=uuid4(), folder=folder
            )

    async def test_a_container_s_empty_folder_round_trips(self, monkeypatch, mock_db_session):
        """The host lists what is under a folder, not the folder itself: that it
        answered at all is what says the folder is there."""
        from pydantic_ai_backends import remote as remote_module

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def tree(self, session_id, path=".", *, max_depth, max_entries):
                entries = {
                    "repo": [{"name": "empty", "path": "repo/empty", "is_dir": True, "size": 0}],
                    "repo/empty": [],
                }
                return WorkspaceTree(entries=entries[path], truncated=False)

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))
        service = SandboxWorkspaceService(mock_db_session)

        whole = await service.folder_zip(_ctx(), conversation_id=uuid4(), folder="repo")
        empty = await service.folder_zip(_ctx(), conversation_id=uuid4(), folder="repo/empty")

        assert await _unzipped(whole) == {"repo/": b"", "repo/empty/": b""}
        assert await _unzipped(empty) == {"empty/": b""}

    async def test_a_stored_workspace_builds_its_document_once_per_zip(
        self, monkeypatch, mock_db_session
    ):
        """Building the document copies every file; once per member was quadratic."""
        stored = StateBackend()
        for index in range(5):
            stored.write_bytes(f"/out/{index}.txt", b"x")
        row = _row(files=dict(stored.files))
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))
        folder = await SandboxWorkspaceService(mock_db_session).folder_zip(
            _ctx(), conversation_id=uuid4(), folder="out"
        )
        built: list[object] = []
        real = sandbox_workspace.StateBackend

        def counting(*args, **kwargs):
            built.append(args)
            return real(*args, **kwargs)

        monkeypatch.setattr(sandbox_workspace, "StateBackend", counting)

        assert len(await _unzipped(folder)) == 6  # five files and their folder
        assert len(built) == 1

    async def test_a_container_folder_is_listed_deep_and_read_through_one_client(
        self, monkeypatch, mock_db_session
    ):
        from pydantic_ai_backends import remote as remote_module

        made: list[object] = []
        asked: list[tuple[str, int, int]] = []

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                made.append(self)

            def tree(self, session_id, path=".", *, max_depth, max_entries):
                asked.append((path, max_depth, max_entries))
                return WorkspaceTree(
                    entries=[
                        {"name": "out", "path": "out", "is_dir": True, "size": 0},
                        {"name": "a.py", "path": "out/a.py", "is_dir": False, "size": 1},
                        {"name": "b.py", "path": "out/deep/b.py", "is_dir": False, "size": 1},
                    ],
                    truncated=False,
                )

            def read_bytes(self, session_id, path):
                return path.encode()

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        folder = await SandboxWorkspaceService(mock_db_session).folder_zip(
            _ctx(), conversation_id=uuid4(), folder="out"
        )

        assert await _unzipped(folder) == {
            "out/": b"",
            "out/a.py": b"out/a.py",
            "out/deep/b.py": b"out/deep/b.py",
        }
        # Deep, and as many entries as the host will list: tooling folders are
        # walked too, and must not be what refuses the download.
        assert asked == [("out", 64, 100_000)]
        # One for the listing, one shared by every read.
        assert len(made) == 2
        assert all(archive.closed for archive in made)

    @pytest.mark.security
    @pytest.mark.parametrize("folder", ["./.agenticos", ".//skills/foo", "./node_modules"])
    async def test_a_container_folder_the_panel_hides_is_not_found_however_spelled(
        self, monkeypatch, mock_db_session, folder
    ):
        """The host is asked for the folder as the panel would spell it, so a
        `./` cannot carry a hidden one past `browsable`."""
        from pydantic_ai_backends import remote as remote_module

        asked: list[str] = []

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def tree(self, session_id, path=".", *, max_depth, max_entries):
                asked.append(path)
                return WorkspaceTree(entries=[], truncated=False)

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        with pytest.raises(NotFoundError):
            await SandboxWorkspaceService(mock_db_session).folder_zip(
                _ctx(), conversation_id=uuid4(), folder=folder
            )
        assert asked == [folder.replace(".//", "./").removeprefix("./")]

    async def test_a_container_folder_spelled_in_container_is_not_zipped_empty(
        self, monkeypatch, mock_db_session
    ):
        """`/workspace/proj` is asked for as `workspace/proj`, which the host does
        not hold - a 404, not a zip of an empty `proj/` beside files it left out."""
        from pydantic_ai_backends import remote as remote_module

        asked: list[str] = []

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def tree(self, session_id, path=".", *, max_depth, max_entries):
                asked.append(path)
                if path != "proj":
                    raise WorkspaceArchiveError('{"detail":"No such directory"}', 404)
                return WorkspaceTree(
                    entries=[{"name": "a", "path": "proj/a", "is_dir": False, "size": 1}],
                    truncated=False,
                )

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        with pytest.raises(NotFoundError, match="No files in this folder"):
            await SandboxWorkspaceService(mock_db_session).folder_zip(
                _ctx(), conversation_id=uuid4(), folder="/workspace/proj"
            )
        assert asked == ["workspace/proj"]

    async def test_a_listing_the_host_cut_short_is_refused_not_zipped(
        self, monkeypatch, mock_db_session
    ):
        from pydantic_ai_backends import remote as remote_module

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def tree(self, session_id, path=".", *, max_depth, max_entries):
                return WorkspaceTree(entries=[], truncated=True)

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        with pytest.raises(ExportTooLargeError):
            await SandboxWorkspaceService(mock_db_session).folder_zip(
                _ctx(), conversation_id=uuid4(), folder=""
            )

    async def test_a_host_that_cannot_be_read_says_why(self, monkeypatch, mock_db_session):
        from pydantic_ai_backends import remote as remote_module

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def tree(self, session_id, path=".", *, max_depth, max_entries):
                raise WorkspaceArchiveError("Could not reach the sandbox service")

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        with pytest.raises(BadRequestError):
            await SandboxWorkspaceService(mock_db_session).folder_zip(
                _ctx(), conversation_id=uuid4(), folder="out"
            )

    async def test_a_workspace_with_no_host_left_has_no_files(self, monkeypatch, mock_db_session):
        row = _row(backend="service", session_id="dc-1", connection_id=None)
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        with pytest.raises(NotFoundError, match="No files"):
            await SandboxWorkspaceService(mock_db_session).folder_zip(
                _ctx(), conversation_id=uuid4(), folder=""
            )

    async def test_a_file_gone_since_the_listing_is_named_in_the_zip(
        self, monkeypatch, mock_db_session
    ):
        from pydantic_ai_backends import remote as remote_module

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def tree(self, session_id, path=".", *, max_depth, max_entries):
                return WorkspaceTree(
                    entries=[{"name": "a", "path": "a", "is_dir": False, "size": 1}],
                    truncated=False,
                )

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))
        monkeypatch.setattr(
            SandboxWorkspaceService, "_read_bytes_from", AsyncMock(return_value=None)
        )
        folder = await SandboxWorkspaceService(mock_db_session).folder_zip(
            _ctx(), conversation_id=uuid4(), folder=""
        )

        assert await _unzipped(folder) == {
            "workspace/": b"",
            "workspace/NOT-INCLUDED.txt": (
                b"These files could not be read, and are not in this zip:\n\n"
                b"workspace/a: No such file\n"
            ),
        }

    @pytest.mark.parametrize(
        ("status", "named"),
        [(400, True), (404, True), (None, False), (502, False)],
    )
    async def test_only_a_refusal_of_one_file_is_skipped(
        self, monkeypatch, mock_db_session, status, named
    ):
        """A file past the host's read ceiling is named in the zip; a host that
        stopped answering ends the download rather than being asked for every
        file left, each up to its timeout."""
        from pydantic_ai_backends import remote as remote_module

        reads: list[str] = []

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def tree(self, session_id, path=".", *, max_depth, max_entries):
                return WorkspaceTree(
                    entries=[
                        {"name": "a", "path": "a", "is_dir": False, "size": 1},
                        {"name": "b", "path": "b", "is_dir": False, "size": 1},
                    ],
                    truncated=False,
                )

            def read_bytes(self, session_id, path):
                reads.append(path)
                raise WorkspaceArchiveError("File is 9437184 bytes, over the read limit", status)

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))
        folder = await SandboxWorkspaceService(mock_db_session).folder_zip(
            _ctx(), conversation_id=uuid4(), folder=""
        )

        if named:
            note = (await _unzipped(folder))["workspace/NOT-INCLUDED.txt"]
            assert b"workspace/a:" in note and b"over the read limit" in note
            assert reads == ["a", "b"]
        else:
            with pytest.raises(ExternalServiceError):
                await _unzipped(folder)
            assert reads == ["a"]

    async def test_a_chat_with_no_workspace_has_nothing_to_zip(self, monkeypatch, mock_db_session):
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[]))
        mock_db_session.scalar = AsyncMock(return_value=None)

        with pytest.raises(NotFoundError):
            await SandboxWorkspaceService(mock_db_session).folder_zip(
                _ctx(), conversation_id=uuid4(), folder=""
            )

    @pytest.mark.security
    async def test_a_folder_leading_outside_is_refused_before_anything_is_read(
        self, monkeypatch, mock_db_session
    ):
        listed = AsyncMock(return_value=[])
        monkeypatch.setattr(workspace_repo, "list_for_conversation", listed)

        with pytest.raises(BadRequestError):
            await SandboxWorkspaceService(mock_db_session).folder_zip(
                _ctx(), conversation_id=uuid4(), folder="../other-conversation"
            )
        listed.assert_not_awaited()


class TestOneFlatListOfFiles:
    """The "which agent is holding a copy of that CSV" view.

    What it owes a reader is that a short answer is never mistaken for a small
    number of files: it is bounded, one host can fail, and both of those are in the
    answer rather than in a log line.
    """

    async def test_every_visible_workspaces_files_arrive_in_one_list(
        self, monkeypatch, mock_db_session
    ):
        from app.repositories import agent as agent_repo

        first = StateBackend()
        first.write_bytes("/report.csv", b"month,total")
        second = StateBackend()
        second.write_bytes("/notes.md", b"hello")
        monkeypatch.setattr(
            workspace_repo,
            "list_for_reader",
            AsyncMock(return_value=[_row(files=dict(first.files)), _row(files=dict(second.files))]),
        )
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert sorted(str(file.info.get("path")) for file in listing.files) == [
            "/notes.md",
            "/report.csv",
        ]
        assert listing.truncated is False

    @pytest.mark.parametrize("truncated", [False, True])
    async def test_host_tree_truncation_is_reported_in_the_flat_listing(
        self, monkeypatch, mock_db_session, truncated: bool
    ) -> None:
        from app.repositories import agent as agent_repo

        monkeypatch.setattr(
            workspace_repo, "list_for_reader", AsyncMock(return_value=[_row(files={})])
        )
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)
        service = SandboxWorkspaceService(mock_db_session)
        monkeypatch.setattr(
            service,
            "_entries_of",
            AsyncMock(return_value=[WorkspaceContents(entries=[], truncated=truncated)]),
        )
        listing = await service.flat_files(_ctx())
        assert listing.truncated is truncated
        assert listing.workspaces_read == 1

    async def test_directories_are_not_files(self, monkeypatch, mock_db_session):
        from app.repositories import agent as agent_repo

        stored = StateBackend()
        stored.write_bytes("/out/report.csv", b"a,b")
        monkeypatch.setattr(
            workspace_repo,
            "list_for_reader",
            AsyncMock(return_value=[_row(files=dict(stored.files))]),
        )
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert all(not file.info.get("is_dir") for file in listing.files)

    async def test_a_partial_answer_says_it_is_partial(self, monkeypatch, mock_db_session):
        """Reading a container-backed workspace is a round trip to its host, so the
        bound is real - and a list that quietly stopped would read as "that is all
        the files there are"."""
        from app.repositories import agent as agent_repo

        monkeypatch.setattr(
            workspace_repo,
            "list_for_reader",
            AsyncMock(return_value=[_row(files={}) for _ in range(3)]),
        )
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx(), limit=2)

        assert listing.truncated is True
        assert listing.workspaces_read == 2

    async def test_one_unreadable_workspace_does_not_empty_the_list(
        self, monkeypatch, mock_db_session
    ):
        from app.repositories import agent as agent_repo

        stored = StateBackend()
        stored.write_bytes("/report.csv", b"a")
        rows = [_row(files=dict(stored.files)), _row(backend="service", connection_id=uuid4())]
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=rows))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)
        service = SandboxWorkspaceService(mock_db_session)
        service.connections = MagicMock(
            resolve=AsyncMock(side_effect=RuntimeError("the host is down"))
        )

        listing = await service.flat_files(_ctx())

        assert [str(file.info.get("path")) for file in listing.files] == ["/report.csv"]
        assert listing.unreadable == 1
        assert listing.workspaces_read == 1

    async def test_host_workspaces_are_read_side_by_side(self, monkeypatch, mock_db_session):
        """The Workspaces page opens on this listing, and it read each host in turn -
        so the page waited for twenty-five walks end to end. Each `ls` here waits at
        a barrier for the other two; read one at a time, all three time out there
        and the listing comes back unreadable."""
        from pydantic_ai_backends import remote as remote_module

        from app.repositories import agent as agent_repo

        meeting = threading.Barrier(3, timeout=5)

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                if path != ".":
                    return []
                meeting.wait()
                return [{"path": f"/{session_id}.csv", "is_dir": False, "size": 1}]

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        rows = [
            _row(backend="service", session_id=f"xc-{n}", connection_id=uuid4()) for n in range(3)
        ]
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=rows))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert listing.unreadable == 0
        assert [str(file.info.get("path")) for file in listing.files] == [
            "/xc-0.csv",
            "/xc-1.csv",
            "/xc-2.csv",
        ]

    async def test_a_silent_host_is_given_up_on_before_the_archive_default(
        self, monkeypatch, mock_db_session
    ):
        """The archive waits sixty seconds by default, and a host that had gone away
        held the whole page that long before it could say so."""
        from pydantic_ai_backends import remote as remote_module

        from app.repositories import agent as agent_repo
        from app.services.sandbox_workspace import _BROWSE_TIMEOUT_SECONDS

        timeouts: list[float | None] = []

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                timeouts.append(timeout)

            def ls(self, session_id, path="."):
                return []

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="xc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert timeouts == [_BROWSE_TIMEOUT_SECONDS]
        assert _BROWSE_TIMEOUT_SECONDS < 60

    async def test_workspaces_read_side_by_side_resolve_their_connection_one_at_a_time(
        self, monkeypatch, mock_db_session
    ):
        """Resolving a connection is a query on the request's one session, and the
        listings now read hosts concurrently. Two workspaces on one connection
        resolve it once, and no two resolves are ever in progress together."""
        import asyncio

        from pydantic_ai_backends import remote as remote_module

        from app.repositories import agent as agent_repo

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                return []

        shared = uuid4()
        resolved: list[UUID] = []
        in_progress = 0
        most = 0

        async def _resolve(self, ctx, connection_id):
            nonlocal in_progress, most
            in_progress += 1
            most = max(most, in_progress)
            # Yield to the loop so an unserialised second resolve would start here.
            await asyncio.sleep(0.01)
            in_progress -= 1
            resolved.append(connection_id)
            return _resolved()

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        monkeypatch.setattr(SandboxConnectionService, "resolve", _resolve)
        rows = [
            _row(backend="service", session_id="xc-1", connection_id=shared),
            _row(backend="service", session_id="xc-2", connection_id=shared),
            _row(backend="service", session_id="xc-3", connection_id=uuid4()),
        ]
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=rows))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert listing.unreadable == 0
        assert most == 1
        assert resolved.count(shared) == 1
        assert len(resolved) == 2

    async def test_each_file_names_the_workspace_it_came_from(self, monkeypatch, mock_db_session):
        """`/report.csv` exists in several workspaces, so a path on its own is
        ambiguous - and who can see it is the whole point of the column."""
        from app.repositories import agent as agent_repo

        stored = StateBackend()
        stored.write_bytes("/report.csv", b"a")
        row = _row(files=dict(stored.files), scope="agent")
        agent = MagicMock(id=row.agent_id)
        agent.name = "Analyst"
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={row.agent_id: agent}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        [file] = listing.files
        assert file.overview.agent_name == "Analyst"
        assert file.overview.access_label == "Everybody who talks to this agent"

    async def test_a_stored_text_file_carries_its_first_lines(self, monkeypatch, mock_db_session):
        """The tile is the one place a file is listed with no hint of its content
        (#138). A stored workspace has the content in the same document the listing
        already read, so the excerpt is nearly free - and bounded, because the tile
        is a hint and the viewer is one click away."""
        from app.repositories import agent as agent_repo

        stored = StateBackend()
        stored.write_bytes("/report.md", ("# Findings\n" + "x" * 500).encode())
        monkeypatch.setattr(
            workspace_repo,
            "list_for_reader",
            AsyncMock(return_value=[_row(files=dict(stored.files))]),
        )
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        [file] = listing.files
        preview = file.preview
        assert preview is not None
        assert preview.startswith("# Findings")
        assert len(preview) <= 200

    def test_an_empty_file_previews_as_nothing(self):
        """An empty band, not an empty string dressed as content."""
        from app.services.sandbox_workspace import stored_preview

        stored = StateBackend()
        stored.write_bytes("/empty.txt", b"")

        assert stored_preview(dict(stored.files["/empty.txt"])) is None

    async def test_binary_content_previews_as_nothing_rather_than_noise(
        self, monkeypatch, mock_db_session
    ):
        from app.repositories import agent as agent_repo

        stored = StateBackend()
        stored.write_bytes("/chart.png", b"\x89PNG\r\n\x1a\n....")
        monkeypatch.setattr(
            workspace_repo,
            "list_for_reader",
            AsyncMock(return_value=[_row(files=dict(stored.files))]),
        )
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        [file] = listing.files
        assert file.preview is None


def _png(size: tuple[int, int] = (600, 400)) -> bytes:
    """A real PNG, because the thing under test is a decoder."""
    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new("RGB", size, "red").save(buffer, format="PNG")
    return buffer.getvalue()


def _png_declaring(size: tuple[int, int]) -> bytes:
    """A PNG whose header claims `size` while its pixels are one red dot.

    A decompression bomb in miniature. What the header declares is what a decoder
    would allocate, and it is all this needs, because the point of the test is that
    nothing ever reaches the pixels.
    """
    import struct
    import zlib

    raw = _png((1, 1))
    start = raw.index(b"IHDR") + 4
    ihdr = struct.pack(">II", *size) + raw[start + 8 : start + 13]
    crc = struct.pack(">I", zlib.crc32(b"IHDR" + ihdr))
    return raw[:start] + ihdr + crc + raw[start + 17 :]


def _rotated_jpeg() -> bytes:
    """A landscape JPEG a camera tagged as portrait, the commonest photograph there is."""
    from io import BytesIO

    from PIL import Image

    image = Image.new("RGB", (600, 400), "red")
    exif = Image.Exif()
    exif[0x0112] = 6
    buffer = BytesIO()
    image.save(buffer, format="JPEG", exif=exif)
    return buffer.getvalue()


def _transparent_png() -> bytes:
    """A logo on nothing: every pixel is black, and every pixel is invisible."""
    from io import BytesIO

    from PIL import Image

    buffer = BytesIO()
    Image.new("RGBA", (600, 400), (0, 0, 0, 0)).save(buffer, format="PNG")
    return buffer.getvalue()


class TestATileDrawsAStoredImage:
    """An image used to be listed under the same grey glyph as a `.parquet` (#827).

    The bytes are base64 in the document the listing already read for the preview,
    so the picture costs a scale rather than a request - which is the constraint
    `FileCard` was written to: a grid of thirty tiles must not be thirty requests.
    """

    def test_a_stored_image_becomes_a_scaled_data_uri(self):
        from app.services.sandbox_workspace import THUMBNAIL_BOX, stored_thumbnail

        stored = StateBackend()
        stored.write_bytes("/chart.png", _png())

        uri = stored_thumbnail("/chart.png", dict(stored.files["/chart.png"]))

        assert uri is not None
        assert uri.startswith("data:image/webp;base64,")
        drawn = _decoded(uri)
        assert drawn.width <= THUMBNAIL_BOX[0]
        assert drawn.height <= THUMBNAIL_BOX[1]
        assert len(uri) < len(_png()), "a tile must not carry more bytes than the file"

    def test_a_text_file_has_no_thumbnail(self):
        from app.services.sandbox_workspace import stored_thumbnail

        stored = StateBackend()
        stored.write_bytes("/report.md", b"# Findings")

        assert stored_thumbnail("/report.md", dict(stored.files["/report.md"])) is None

    def test_a_host_backed_file_has_no_thumbnail(self):
        """The listing does not visit a host per file, so there are no bytes to scale."""
        from app.services.sandbox_workspace import stored_thumbnail

        assert stored_thumbnail("/chart.png", None) is None

    def test_a_binary_that_is_not_an_offered_image_is_never_decoded(self):
        """A suffix outside the set is refused before anything reaches Pillow - which
        is what keeps a zip, an `.svg` or a `.parquet` off the decoder entirely."""
        from app.services.sandbox_workspace import stored_thumbnail

        stored = StateBackend()
        stored.write_bytes("/archive.zip", _png())

        assert stored_thumbnail("/archive.zip", dict(stored.files["/archive.zip"])) is None

    def test_an_image_too_large_to_scale_keeps_its_mark(self, monkeypatch):
        from app.services import sandbox_workspace

        stored = StateBackend()
        stored.write_bytes("/photo.png", _png())
        monkeypatch.setattr(sandbox_workspace, "THUMBNAIL_SOURCE_LIMIT", 8)

        assert (
            sandbox_workspace.stored_thumbnail("/photo.png", dict(stored.files["/photo.png"]))
            is None
        )

    def test_an_image_declaring_more_pixels_than_it_holds_is_never_decoded(self, caplog):
        """The byte limit is no bound on what a decode costs: this one is under a
        kilobyte and claims 64 megapixels, which `thumbnail()` would allocate on a
        request somebody made by opening a page - and which is well under the 89 that
        Pillow's own ceiling refuses, so nothing else here would stop it. The header
        is read before any pixel is, and the absent decoder complaint is the evidence
        that none was.
        """
        from app.services.sandbox_workspace import stored_thumbnail

        stored = StateBackend()
        stored.write_bytes("/bomb.png", _png_declaring((8000, 8000)))

        with caplog.at_level(logging.WARNING):
            assert stored_thumbnail("/bomb.png", dict(stored.files["/bomb.png"])) is None

        assert "workspace_thumbnail_failed" not in caplog.text

    def test_a_photograph_is_turned_upright_before_it_is_scaled(self):
        """Orientation lives in EXIF rather than in the pixels, so a scale that
        ignores it draws a portrait photograph on its side."""
        from app.services.sandbox_workspace import stored_thumbnail

        stored = StateBackend()
        stored.write_bytes("/holiday.jpg", _rotated_jpeg())

        uri = stored_thumbnail("/holiday.jpg", dict(stored.files["/holiday.jpg"]))

        assert uri is not None
        drawn = _decoded(uri)
        assert drawn.height > drawn.width

    def test_a_transparent_image_is_not_flattened_onto_black(self):
        """Converting to RGB does not remove what the alpha channel hid - it paints
        it, so a logo drawn on nothing arrives as a black rectangle."""
        from app.services.sandbox_workspace import stored_thumbnail

        stored = StateBackend()
        stored.write_bytes("/logo.png", _transparent_png())

        uri = stored_thumbnail("/logo.png", dict(stored.files["/logo.png"]))

        assert uri is not None
        drawn = _decoded(uri)
        assert drawn.mode == "RGBA"
        assert drawn.getpixel((0, 0))[3] == 0

    def test_a_png_that_is_not_one_is_logged_and_drawn_as_a_mark(self, caplog):
        """An agent that wrote nonsense under a `.png` name must not take out the
        listing of every other file beside it."""
        from app.services.sandbox_workspace import stored_thumbnail

        stored = StateBackend()
        stored.write_bytes("/chart.png", b"\x89PNG\r\n\x1a\n....")

        with caplog.at_level(logging.WARNING):
            assert stored_thumbnail("/chart.png", dict(stored.files["/chart.png"])) is None

        assert "workspace_thumbnail_failed" in caplog.text

    def test_content_that_is_not_base64_is_logged_and_drawn_as_a_mark(self, caplog):
        from app.services.sandbox_workspace import stored_thumbnail

        with caplog.at_level(logging.WARNING):
            assert (
                stored_thumbnail("/chart.png", {"encoding": "base64", "content": ["!!!"]}) is None
            )

        assert "workspace_thumbnail_undecodable" in caplog.text

    async def test_the_listing_carries_the_thumbnail(self, monkeypatch, mock_db_session):
        from app.repositories import agent as agent_repo

        stored = StateBackend()
        stored.write_bytes("/chart.png", _png())
        monkeypatch.setattr(
            workspace_repo,
            "list_for_reader",
            AsyncMock(return_value=[_row(files=dict(stored.files))]),
        )
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        [file] = listing.files
        assert file.preview is None
        assert file.thumbnail is not None


def _decoded(uri: str):
    """The picture a `data:` URI holds, so a test can assert on its dimensions."""
    import base64
    from io import BytesIO

    from PIL import Image

    return Image.open(BytesIO(base64.b64decode(uri.split(",", 1)[1])))


class TestWhatReadingAHostCosts:
    """The resources a read acquires, and that it gives them back.

    Neither of these is visible from the answer a caller gets, which is why they
    went unnoticed: the archive fakes were instant and had no client to leak, so
    every one of these paths was covered and neither defect was reachable by a
    test. Both are asserted directly here rather than inferred.
    """

    @staticmethod
    def _archive_recording(monkeypatch, *, ls_fails: bool = False) -> list:
        from pydantic_ai_backends import remote as remote_module

        made: list = []

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                made.append(self)

            def ls(self, session_id, path="."):
                if ls_fails:
                    raise RuntimeError("This service keeps no workspaces on disk.")
                return [{"path": "/run.py", "size": 8, "is_dir": False}]

            # Both, because the two reads are for two readers: `read_bytes` serves
            # the viewer its own text, `read` numbers the lines for a model.
            def read_bytes(self, session_id, path):
                return b"print(1)"

            def read(self, session_id, path):
                return "     1\tprint(1)"

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        return made

    async def test_a_listing_closes_the_client_it_opened(self, monkeypatch, mock_db_session):
        """`WorkspaceArchive` owns an `httpx.Client`, and nothing used to release
        it - so a connection pool was abandoned on every read."""
        made = self._archive_recording(monkeypatch)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        await SandboxWorkspaceService(mock_db_session).listing(_ctx(), conversation_id=uuid4())

        assert [archive.closed for archive in made] == [True]

    async def test_a_host_that_raises_still_has_its_client_closed(
        self, monkeypatch, mock_db_session
    ):
        """The failing path is the one that matters: a service keeping nothing on
        disk is the commonest answer here, so it is the commonest leak."""
        made = self._archive_recording(monkeypatch, ls_fails=True)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        found = await SandboxWorkspaceService(mock_db_session).listing(
            _ctx(), conversation_id=uuid4()
        )

        assert found is not None
        assert found[1].unreadable_reason is not None
        assert [archive.closed for archive in made] == [True]

    async def test_a_read_closes_the_client_it_opened(self, monkeypatch, mock_db_session):
        made = self._archive_recording(monkeypatch)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))

        await SandboxWorkspaceService(mock_db_session).read_file_of(_ctx(), row.id, path="/run.py")

        assert made
        assert all(archive.closed for archive in made)

    async def test_a_host_is_asked_once_for_every_workspace_it_holds(
        self, monkeypatch, mock_db_session
    ):
        """#2248: a `tree` per workspace was eighteen requests and connections for
        one Documents page on production. Now one `trees` per host, through one
        client kept for the request - its thumbnails too - and closed at the end."""
        from app.repositories import agent as agent_repo

        made = self._archive_recording(monkeypatch)
        first, second = uuid4(), uuid4()
        _serve(monkeypatch, _resolved())
        rows = [
            *(_row(backend="service", session_id=f"a-{n}", connection_id=first) for n in range(3)),
            _row(backend="service", session_id="b-0", connection_id=second),
        ]
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=rows))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert listing.workspaces_read == 4
        assert sorted(asked for archive in made for asked in archive.trees_asked) == [
            ["a-0", "a-1", "a-2"],
            ["b-0"],
        ]
        assert [archive.closed for archive in made] == [True, True]

    async def test_a_page_past_the_batch_bound_is_asked_in_batches(
        self, monkeypatch, mock_db_session
    ):
        from app.repositories import agent as agent_repo
        from app.services import sandbox_workspace as module

        made = self._archive_recording(monkeypatch)
        monkeypatch.setattr(module, "MAX_TREES", 2)
        connection = uuid4()
        _serve(monkeypatch, _resolved())
        rows = [
            _row(backend="service", session_id=f"dc-{n}", connection_id=connection)
            for n in range(5)
        ]
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=rows))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert listing.workspaces_read == 5
        assert sorted(len(asked) for archive in made for asked in archive.trees_asked) == [1, 2, 2]
        assert len(made) == 1

    async def test_one_workspace_the_host_cannot_list_is_unreadable_alone(
        self, monkeypatch, mock_db_session
    ):
        from pydantic_ai_backends import remote as remote_module

        from app.repositories import agent as agent_repo

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                if session_id == "gone":
                    raise RuntimeError("no such workspace")
                return [{"path": "/run.py", "size": 8, "is_dir": False}]

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        connection = uuid4()
        _serve(monkeypatch, _resolved())
        rows = [
            _row(backend="service", session_id="kept", connection_id=connection),
            _row(backend="service", session_id="gone", connection_id=connection),
        ]
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=rows))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert (listing.workspaces_read, listing.unreadable) == (1, 1)
        assert [file.overview.row.session_id for file in listing.files] == ["kept"]

    async def test_a_host_that_cannot_be_asked_leaves_every_workspace_on_it_unreadable(
        self, monkeypatch, mock_db_session, caplog
    ):
        from pydantic_ai_backends import remote as remote_module

        from app.repositories import agent as agent_repo

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def trees(self, session_ids, path=".", *, max_depth, max_entries):
                raise WorkspaceArchiveError("Could not reach the sandbox service")

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        connection = uuid4()
        _serve(monkeypatch, _resolved())
        rows = [
            _row(backend="service", session_id=f"dc-{n}", connection_id=connection)
            for n in range(3)
        ]
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=rows))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        with caplog.at_level(logging.WARNING, logger="app.services.sandbox_workspace"):
            listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert (listing.workspaces_read, listing.unreadable) == (0, 3)
        assert [r.message for r in caplog.records].count("workspace_listing_failed") == 1

    async def test_a_host_listing_cut_short_says_so(self, monkeypatch, mock_db_session, caplog):
        from pydantic_ai_backends import remote as remote_module

        from app.repositories import agent as agent_repo

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def trees(self, session_ids, path=".", *, max_depth, max_entries):
                entry = cast(FileInfo, {"path": "/a.txt", "size": 1, "is_dir": False})
                return {s: WorkspaceTree(entries=[entry], truncated=True) for s in session_ids}

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        rows = [_row(backend="service", session_id="big", connection_id=uuid4())]
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=rows))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        with caplog.at_level(logging.WARNING, logger="app.services.sandbox_workspace"):
            listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert [file.info["path"] for file in listing.files] == ["/a.txt"]
        assert "workspace_listing_truncated" in [r.message for r in caplog.records]

    async def test_a_workspace_with_no_host_to_ask_lists_nothing(
        self, monkeypatch, mock_db_session
    ):
        """A Daytona sandbox keeps no host volume of ours: nothing to list, and no error."""
        from app.repositories import agent as agent_repo

        self._archive_recording(monkeypatch)
        _serve(monkeypatch, _resolved(kind="daytona"))
        rows = [_row(backend="service", session_id="dt-1", connection_id=uuid4())]
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=rows))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert (listing.workspaces_read, listing.unreadable, listing.files) == (1, 0, [])

    async def test_one_host_is_resolved_once_however_many_workspaces_it_holds(
        self, monkeypatch, mock_db_session
    ):
        """`resolve` is a query plus a vault unwrap, and this asked it per row - so
        a reader with twenty workspaces on one host paid twenty of each to read one
        page."""
        from app.repositories import agent as agent_repo

        self._archive_recording(monkeypatch)
        connection = uuid4()
        resolves = 0

        async def _resolve(self, ctx, connection_id):
            nonlocal resolves
            resolves += 1
            return _resolved()

        monkeypatch.setattr(SandboxConnectionService, "resolve", _resolve)
        rows = [
            _row(backend="service", session_id=f"dc-{n}", connection_id=connection)
            for n in range(4)
        ]
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=rows))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert listing.workspaces_read == 4
        assert resolves == 1

    async def test_two_hosts_are_resolved_separately(self, monkeypatch, mock_db_session):
        """The cache is keyed on the connection, so a second host is a second
        answer rather than the first one reused."""
        from app.repositories import agent as agent_repo

        self._archive_recording(monkeypatch)
        seen: list = []

        async def _resolve(self, ctx, connection_id):
            seen.append(connection_id)
            return _resolved()

        monkeypatch.setattr(SandboxConnectionService, "resolve", _resolve)
        first, second = uuid4(), uuid4()
        rows = [
            _row(backend="service", session_id="dc-1", connection_id=first),
            _row(backend="service", session_id="dc-2", connection_id=second),
        ]
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=rows))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert sorted(map(str, seen)) == sorted(map(str, [first, second]))


class _Sandboxes:
    """Every sandbox the service asked a provider for, each a real directory with a real shell.

    Stands in for `SandboxdWorkspace` and `DaytonaWorkspace` at the one place the
    service builds them: a test reads what was asked of the provider - which
    session, which runtime, whose key - and the commands the service runs reach
    an actual `rm` in `root` rather than an assertion about a string.
    """

    def __init__(self, root: Path) -> None:
        self.root = root
        self.made: list[dict[str, object]] = []
        self.commands: list[list[str]] = []
        self.destroyed: list[WorkspaceRef] = []
        self.failing: CommandResult | None = None
        self.unreachable: Exception | None = None
        self.attached: list[WorkspaceRef | None] = []
        """The ref each backend was asked for: `None` opens by name, a ref only attaches."""
        self.gone = False
        """Whether the session a ref names was purged on the host."""

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        from app.services import sandbox_workspace

        sandboxes = self

        class _Backend(LocalWorkspaceBackend):
            def __init__(self, named: WorkspaceRef, *, attach_only: bool) -> None:
                super().__init__(sandboxes.root)
                self._named = named
                self._attach_only = attach_only
                self._opened = attach_only

            @property
            def ref(self) -> WorkspaceRef | None:
                # As a provider's backend: a ref it was given from the start, one
                # it opens by name only after the first operation.
                return self._named if self._opened else None

            async def working_dir(self) -> str:
                if self._attach_only and sandboxes.gone:
                    raise WorkspaceUnavailableError(f"session {self._named.id!r} no longer exists")
                self._opened = True
                return await super().working_dir()

            async def run(
                self,
                command: WorkspaceCommand,
                *,
                shell: bool = False,
                env: Mapping[str, str] | None = None,
                timeout: float | None = None,
            ) -> CommandResult:
                assert not isinstance(command, str), "the service runs argv, never a shell line"
                sandboxes.commands.append(list(command))
                if sandboxes.failing is not None:
                    return sandboxes.failing
                return await super().run(command, shell=shell, env=env, timeout=timeout)

        class _Provider:
            provider: str
            name: str

            def __init__(self, **kwargs: object) -> None:
                sandboxes.made.append(kwargs)

            def backend(self, ref: WorkspaceRef | None = None) -> _Backend:
                sandboxes.attached.append(ref)
                named = ref or WorkspaceRef(provider=self.provider, id=self.name)
                return _Backend(named, attach_only=ref is not None)

            async def destroy(self, ref: WorkspaceRef) -> None:
                if sandboxes.unreachable is not None:
                    raise sandboxes.unreachable
                sandboxes.destroyed.append(ref)

        class _Sandboxd(_Provider):
            def __init__(self, **kwargs: object) -> None:
                super().__init__(**kwargs)
                self.provider = str(kwargs["provider"])
                self.name = str(kwargs["session_name"])
                self.service_url = str(kwargs["service_url"])

        class _Daytona(_Provider):
            def __init__(self, **kwargs: object) -> None:
                super().__init__(**kwargs)
                self.provider = "daytona"
                self.name = str(kwargs["sandbox_name"])

        monkeypatch.setattr(sandbox_workspace, "SandboxdWorkspace", _Sandboxd)
        monkeypatch.setattr(sandbox_workspace, "DaytonaWorkspace", _Daytona)


@pytest.fixture
def sandboxes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _Sandboxes:
    installed = _Sandboxes(tmp_path)
    installed.install(monkeypatch)
    return installed


def _a_row_is_created(monkeypatch: pytest.MonkeyPatch) -> AsyncMock:
    monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=None))
    created = AsyncMock(return_value=_row(backend="service"))
    monkeypatch.setattr(workspace_repo, "create", created)
    return created


class TestRecordedTaskWorkspace:
    async def test_reading_undo_permissions_never_opens_a_provider_client(
        self, recorded: SimpleNamespace, sandboxes: _Sandboxes
    ) -> None:
        rows = await recorded.service.recorded_for_task(
            recorded.ctx, conversation_id=recorded.conversation.id, ref=recorded.ref
        )
        assert rows == [(recorded.row, recorded.row.connection_id)]
        assert sandboxes.made == sandboxes.attached == []

    @pytest.fixture
    def recorded(
        self, monkeypatch: pytest.MonkeyPatch, mock_db_session: AsyncMock
    ) -> SimpleNamespace:
        from app.services import project_workspace_guard
        from app.services.agent_registry import AgentRegistryService
        from app.services.conversation import ConversationService

        ctx = _ctx()
        conversation_id = uuid4()
        connection = _resolved()
        _serve(monkeypatch, connection)
        row = _row(
            organization_id=ctx.organization_id,
            backend="service",
            connection_id=connection.row.id,
            conversation_id=conversation_id,
            session_id="original",
            project_id=None,
        )
        conversation = SimpleNamespace(id=conversation_id, project_id=None)
        reader = AsyncMock(return_value=conversation)
        monkeypatch.setattr(ConversationService, "get_conversation", reader)
        registry = AsyncMock()
        monkeypatch.setattr(AgentRegistryService, "get", registry)
        rows = AsyncMock(return_value=[row])
        monkeypatch.setattr(workspace_repo, "for_session", rows)
        current = AsyncMock(return_value=row)
        monkeypatch.setattr(workspace_repo, "get_for_project", current)
        project = AsyncMock(return_value=SimpleNamespace(id=uuid4()))
        monkeypatch.setattr(project_workspace_guard, "project_for_workspace", project)
        return SimpleNamespace(
            ctx=ctx,
            conversation=conversation,
            row=row,
            rows=rows,
            current=current,
            reader=reader,
            registry=registry,
            project=project,
            ref=WorkspaceRef(provider=f"sandboxd:{connection.row.id}", id="original"),
            service=SandboxWorkspaceService(mock_db_session),
        )

    async def test_it_attaches_the_original_session_after_the_conversation_write_check(
        self, recorded: SimpleNamespace, sandboxes: _Sandboxes
    ) -> None:
        async with recorded.service.open_recorded(
            recorded.ctx, conversation_id=recorded.conversation.id, ref=recorded.ref
        ) as workspace:
            assert workspace.ref == recorded.ref
        assert sandboxes.attached == [recorded.ref]
        assert recorded.reader.await_args.kwargs["for_write"] is True
        assert recorded.reader.await_args.kwargs["turn"] is True
        assert recorded.rows.await_args.kwargs["organization_id"] == recorded.ctx.organization_id
        assert sandboxes.commands == []

    @pytest.mark.security
    @pytest.mark.parametrize(
        "reason",
        [
            "no-connection",
            "state",
            "other-conversation",
            "other-user",
            "no-agent",
            "run-scope",
            "provider",
            "other-project",
            "moved-project",
            "missing-project-workspace",
        ],
    )
    async def test_unavailable_or_unwritable_workspaces_never_attach(
        self, recorded: SimpleNamespace, sandboxes: _Sandboxes, reason: str
    ) -> None:
        row = recorded.row
        if reason == "no-connection":
            row.connection_id = None
        elif reason == "state":
            row.backend = "state"
        elif reason == "other-conversation":
            row.conversation_id = uuid4()
        elif reason == "other-user":
            row.scope, row.owner_ref = "user", "someone-else"
        elif reason == "no-agent":
            row.scope, row.agent_id = "agent", None
        elif reason == "run-scope":
            row.scope = "run"
        elif reason == "provider":
            recorded.ref = WorkspaceRef(provider="sandboxd:another-host", id="original")
        else:
            row.project_id = uuid4()
            if reason != "other-project":
                recorded.conversation.project_id = row.project_id
                recorded.project.return_value.id = row.project_id
                recorded.current.return_value = (
                    None if reason == "missing-project-workspace" else SimpleNamespace(id=uuid4())
                )
        with pytest.raises(NotFoundError):
            async with recorded.service.open_recorded(
                recorded.ctx, conversation_id=recorded.conversation.id, ref=recorded.ref
            ):
                pytest.fail("unavailable workspace attached")
        assert sandboxes.attached == []

    @pytest.mark.parametrize("scope", ["user", "agent", "channel", "project"])
    @pytest.mark.security
    async def test_shared_scopes_cannot_prove_which_task_owned_the_snapshot(
        self, recorded: SimpleNamespace, sandboxes: _Sandboxes, scope: str
    ) -> None:
        recorded.row.scope = scope
        if scope == "user":
            recorded.row.owner_ref = str(recorded.ctx.user_id)
        if scope == "project":
            recorded.row.project_id = uuid4()
            recorded.conversation.project_id = recorded.row.project_id
            recorded.project.return_value.id = recorded.row.project_id
        with pytest.raises(NotFoundError):
            async with recorded.service.open_recorded(
                recorded.ctx, conversation_id=recorded.conversation.id, ref=recorded.ref
            ):
                pytest.fail("shared snapshot must remain read-only")
        assert sandboxes.attached == []

    @pytest.mark.security
    async def test_a_revoked_conversation_write_is_refused_before_finding_a_container(
        self, recorded: SimpleNamespace, sandboxes: _Sandboxes
    ) -> None:
        recorded.reader.side_effect = NotFoundError(message="Conversation not found", details={})
        with pytest.raises(NotFoundError):
            async with recorded.service.open_recorded(
                recorded.ctx, conversation_id=recorded.conversation.id, ref=recorded.ref
            ):
                pytest.fail("read-only conversation attached")
        recorded.rows.assert_not_awaited()
        assert sandboxes.attached == []

    async def test_an_owned_opensandbox_transport_is_closed_without_destroying_its_session(
        self, recorded: SimpleNamespace, sandboxes: _Sandboxes, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        closed = AsyncMock()
        async with recorded.service.open_recorded(
            recorded.ctx, conversation_id=recorded.conversation.id, ref=recorded.ref
        ) as workspace:
            backend = workspace.backend
            monkeypatch.setattr(sandbox_workspace, "OrgOpenSandboxBackend", type(backend))
            monkeypatch.setattr(backend, "aclose", closed, raising=False)
        closed.assert_awaited_once()
        assert sandboxes.destroyed == []


class TestContainerBackedWorkspaces:
    """The paths that talk to something outside this process."""

    @pytest.mark.security
    @pytest.mark.parametrize("writer", ["running", "pending"])
    async def test_a_workspace_with_an_active_writer_or_unknown_undo_does_not_open_another_provider(
        self,
        monkeypatch: pytest.MonkeyPatch,
        mock_db_session: AsyncMock,
        sandboxes: _Sandboxes,
        conversation_writers: SimpleNamespace,
        writer: str,
    ) -> None:
        getattr(conversation_writers, writer).return_value = True
        _serve(monkeypatch, _resolved())
        with pytest.raises(AlreadyExistsError):
            await SandboxWorkspaceService(mock_db_session).open(
                _spec(backend="service"), ctx=_ctx(), identity=_identity()
            )
        assert sandboxes.made == sandboxes.attached == []

    async def test_a_container_workspace_is_the_session_named_by_its_scope(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """The scope key names the session, so every run of a scope reaches the
        same one - the first of two concurrent runs creates it and the other
        attaches - and `tenant` is the service's capacity accounting."""
        resolved = _resolved()
        _serve(monkeypatch, resolved)
        created = _a_row_is_created(monkeypatch)
        identity = _identity()

        workspace = await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service", runtime="python"), ctx=_ctx(), identity=identity
        )

        assert workspace is not None
        assert workspace.kind == "service"
        [made] = sandboxes.made
        assert made["service_url"] == "http://sandboxd:8080"
        assert made["token"] == "service-token"
        assert made["tenant"] == str(identity.organization_id)
        assert made["runtime"] == "python"
        assert made["session_name"] == workspace.scope_key
        # One provider name per connection, so a ref from one host is never
        # read as a session on another.
        assert made["provider"] == f"sandboxd:{resolved.row.id}"
        # Opened by name: nothing has been opened for this scope yet.
        assert sandboxes.attached == [None]
        # The row records the connection: deleting the conversation purges the
        # sandbox through it, and nothing later has the spec.
        assert created.await_args.kwargs["connection_id"] == resolved.row.id

    async def test_what_the_agent_does_there_is_recorded(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """#1061: the service's own log is a ring buffer gone on restart."""
        _serve(monkeypatch, _resolved())
        _a_row_is_created(monkeypatch)

        workspace = await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service"), ctx=_ctx(), identity=_identity()
        )

        assert workspace is not None
        assert isinstance(workspace.workspace, RecordingWorkspace)
        await workspace.workspace.write_text("notes.txt", "kept")
        assert (sandboxes.root / "notes.txt").read_text() == "kept"

    @pytest.mark.parametrize(
        ("zone", "seen"), [("Asia/Ho_Chi_Minh", "Asia/Ho_Chi_Minh"), (None, "")]
    )
    async def test_commands_keep_the_run_s_time_zone(
        self, monkeypatch, mock_db_session, sandboxes, zone: str | None, seen: str
    ):
        """The image keeps UTC and `sandboxd` takes no container settings, so the
        run's zone travels as `TZ` on each command, still recorded as it ran."""
        _serve(monkeypatch, _resolved())
        _a_row_is_created(monkeypatch)

        workspace = await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service"), ctx=_ctx(), identity=_identity(), time_zone=zone
        )

        assert workspace is not None
        assert isinstance(workspace.workspace, RecordingWorkspace)
        result = await workspace.workspace.run(["sh", "-c", 'printf %s "$TZ"'])
        assert result.stdout == seen
        # Not a setting of the provider: one session serves runs in several zones.
        assert "env" not in sandboxes.made[0]

    async def test_a_project_container_keeps_the_run_s_time_zone(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        _serve(monkeypatch, _resolved())
        _a_row_is_created(monkeypatch)
        project = MagicMock(
            id=uuid4(),
            workspace_generation=uuid4(),
            backend="service",
            sandbox_connection_id=None,
            runtime=None,
        )

        workspace = await SandboxWorkspaceService(mock_db_session).open_project(
            _ctx(), project, time_zone="Asia/Ho_Chi_Minh"
        )

        result = await workspace.workspace.run(["sh", "-c", 'printf %s "$TZ"'])
        assert result.stdout == "Asia/Ho_Chi_Minh"

    async def test_moving_an_agent_to_another_host_opens_a_new_workspace(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """The row records which host holds the files, and every read trusts it.

        `touch` only moves `last_used_at`, so reattaching kept the old
        `connection_id` - the run wrote to the new host while the file panel, the
        browser and the purge on delete all resolved the old one. Since the key
        now carries the host, the two no longer collide and there is nothing to
        re-point.

        `connection_id=None` means "the organization's default", so this is
        reached by marking a second connection default, without editing a spec.
        """
        _a_row_is_created(monkeypatch)
        identity = _identity()
        service = SandboxWorkspaceService(mock_db_session)

        _serve(monkeypatch, _resolved())
        first = await service.open(_spec(backend="service"), ctx=_ctx(), identity=identity)
        _serve(monkeypatch, _resolved(base_url="http://sandboxd-two:8080"))
        second = await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service"), ctx=_ctx(), identity=identity
        )

        assert first is not None and second is not None
        assert first.scope_key != second.scope_key

    async def test_a_scope_it_cannot_key_is_refused_before_a_host_is_resolved(
        self, monkeypatch, mock_db_session
    ):
        """Otherwise a run that was never going to work reports what is wrong with
        a host it would not have used - and pays a query and a vault unwrap first."""
        _serve(monkeypatch, RuntimeError("the connection should not have been resolved"))
        service = SandboxWorkspaceService(mock_db_session)

        with pytest.raises(BadRequestError):
            await service.open(
                _spec(backend="service", session_scope="user"),
                ctx=_ctx(),
                identity=_identity(user_id=None),
            )

    async def test_a_connection_with_no_address_is_refused_rather_than_called(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """Without an address the client would post the organization's token at
        whatever a relative URL resolves to."""
        _serve(monkeypatch, _resolved(base_url=None))
        _a_row_is_created(monkeypatch)

        with pytest.raises(BadRequestError, match="no address"):
            await SandboxWorkspaceService(mock_db_session).open(
                _spec(backend="service"), ctx=_ctx(), identity=_identity()
            )

        assert sandboxes.made == []

    async def test_the_connections_runtime_is_used_when_the_spec_names_none(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """Three levels, each answering a different question: what this agent
        needs, what this host prefers, and what exists at all."""
        _serve(monkeypatch, _resolved(default_runtime="data-science"))
        _a_row_is_created(monkeypatch)

        await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service"), ctx=_ctx(), identity=_identity()
        )

        assert sandboxes.made[0]["runtime"] == "data-science"

    async def test_a_container_workspace_carries_what_is_installed_in_it(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """The run has to tell its model, and only the open knows which runtime it
        resolved to. Without it an agent writes a PDF extractor beside the `lit`
        that would have read the file."""
        _serve(monkeypatch, _resolved(default_runtime="workbench"))
        _a_row_is_created(monkeypatch)

        opened = await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service"), ctx=_ctx(), identity=_identity()
        )

        assert opened is not None
        assert opened.briefing is not None
        assert "liteparse" in opened.briefing

    async def test_a_runtime_this_deployment_does_not_ship_is_described_to_nobody(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """A host can be started with an allowlist of its own, and inventing a
        package list for one of its images would be a prompt that lies."""
        _serve(monkeypatch, _resolved(default_runtime="their-own-image"))
        _a_row_is_created(monkeypatch)

        opened = await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service"), ctx=_ctx(), identity=_identity()
        )

        assert opened is not None
        assert opened.briefing is None

    async def test_a_daytona_connection_uses_the_organizations_own_key(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """Daytona bills an account the *organization* owns, so the key comes
        from that organization's vault by way of its connection. The SDK's own
        `DAYTONA_API_KEY` fallback would put every tenant's sandboxes on
        whichever account the deployment happened to configure."""
        monkeypatch.setenv("DAYTONA_API_KEY", "the-deployments-own-key")
        _serve(monkeypatch, _resolved(kind="daytona", base_url=None, token="dtn-live-key"))
        _a_row_is_created(monkeypatch)

        workspace = await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service"), ctx=_ctx(), identity=_identity()
        )

        assert workspace is not None
        [made] = sandboxes.made
        assert made["config"].api_key == "dtn-live-key"
        assert made["sandbox_name"] == workspace.scope_key

    async def test_the_spec_may_name_a_connection_other_than_the_default(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """Two hosts is the whole reason connections are rows. An agent that
        names one has to reach that one, not whichever is marked default."""
        asked: list[UUID | None] = []

        async def _resolve(self, ctx, connection_id):
            asked.append(connection_id)
            return _resolved()

        monkeypatch.setattr(SandboxConnectionService, "assert_workspace_kind", AsyncMock())
        monkeypatch.setattr(SandboxConnectionService, "resolve", _resolve)
        _a_row_is_created(monkeypatch)
        named = uuid4()

        await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service", connection_id=str(named)), ctx=_ctx(), identity=_identity()
        )

        assert asked == [named]

    @pytest.mark.parametrize("kind", ["docker", "daytona"])
    async def test_a_run_scoped_sandbox_is_destroyed_when_the_run_ends(
        self, monkeypatch, mock_db_session, sandboxes, kind
    ):
        """A container has `sandboxd`'s idle reaper behind it; a Daytona sandbox
        has nothing, and is billed to the organization until it is deleted - so
        the call has to land for both."""
        _serve(monkeypatch, _resolved(kind=kind))
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(
            _spec(backend="service", session_scope="run"), ctx=_ctx(), identity=_identity()
        )
        assert workspace is not None
        await workspace.workspace.write_text("notes.txt", "this run's")
        await service.close(workspace)

        assert sandboxes.destroyed == [workspace.workspace.ref]
        assert sandboxes.destroyed[0].id == workspace.scope_key

    async def test_a_run_scoped_sandbox_nothing_touched_is_never_asked_for(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """The session opens on the first operation, so a run that never used its
        workspace has nothing on the host, and removing it would be a round trip -
        or, on Daytona, a lookup - for nothing."""
        _serve(monkeypatch, _resolved())
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(
            _spec(backend="service", session_scope="run"), ctx=_ctx(), identity=_identity()
        )
        await service.close(workspace)

        assert sandboxes.destroyed == []

    async def test_a_conversation_scoped_sandbox_outlives_the_run(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """The next turn is meant to find the files this one wrote."""
        _serve(monkeypatch, _resolved())
        _a_row_is_created(monkeypatch)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(backend="service"), ctx=_ctx(), identity=_identity())
        await service.close(workspace)

        assert sandboxes.destroyed == []

    async def test_a_runs_spills_are_pruned_off_a_workspace_that_outlives_it(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """The container half of #803: a `conversation`/`user`/`agent`-scoped
        workspace keeps its filesystem across runs, so the spills this run wrote
        are deleted at close - by handle, so a concurrent run's spills survive -
        and the emptied run directories are offered to `rmdir`, deepest first.
        """
        _serve(monkeypatch, _resolved())
        _a_row_is_created(monkeypatch)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(backend="service"), ctx=_ctx(), identity=_identity())
        assert workspace is not None
        workspace.spills.extend(
            ["/workspace/tool_output/run-1/call-1.0", "tool_output/run-1/call-2.0"]
        )
        await service.close(workspace)

        removed, emptied = sandboxes.commands
        assert removed == [
            "rm",
            "-f",
            "--",
            "/workspace/tool_output/run-1/call-1.0",
            "tool_output/run-1/call-2.0",
        ]
        assert emptied[:2] == ["rmdir", "--"]
        assert emptied.index("/workspace/tool_output/run-1") < emptied.index(
            "/workspace/tool_output"
        )

    @pytest.mark.parametrize(
        ("spill", "keep_spills"),
        [
            # A parked run's history still names its spills.
            ("/workspace/tool_output/run-1/call-1.0", True),
            # Only the overflow store appends to the log, but the delete is a
            # command - so every path is checked against the invariant that
            # makes it safe.
            ("/workspace/report.md", False),
            # `PurePosixPath` does not resolve `..`, so this would pass an
            # ancestor check while naming a file outside the spill directory.
            ("/workspace/tool_output/../../etc/passwd", False),
            (None, False),
        ],
        ids=["parked", "outside-the-prefix", "parent-traversal", "no-spills"],
    )
    async def test_nothing_is_deleted_that_is_not_this_runs_spill(
        self, monkeypatch, mock_db_session, sandboxes, spill, keep_spills
    ):
        _serve(monkeypatch, _resolved())
        _a_row_is_created(monkeypatch)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(backend="service"), ctx=_ctx(), identity=_identity())
        assert workspace is not None
        if spill is not None:
            workspace.spills.append(spill)
        await service.close(workspace, keep_spills=keep_spills)

        assert sandboxes.commands == []

    async def test_a_failed_prune_is_logged_rather_than_raised(
        self, monkeypatch, mock_db_session, sandboxes, caplog
    ):
        sandboxes.failing = CommandResult(
            exit_code=1, stdout="", stderr="rm: read-only file system"
        )
        _serve(monkeypatch, _resolved())
        _a_row_is_created(monkeypatch)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(backend="service"), ctx=_ctx(), identity=_identity())
        assert workspace is not None
        workspace.spills.append("/workspace/tool_output/run-1/call-1.0")

        with caplog.at_level(logging.WARNING):
            await service.close(workspace)

        [record] = [r for r in caplog.records if r.message == "workspace_spill_prune_failed"]
        assert record.handles == 1
        assert "read-only" in record.output

    async def test_the_prune_deletes_through_a_real_shell(
        self, monkeypatch, mock_db_session, sandboxes, caplog
    ):
        """What a real `rm` and `rmdir` do with the argv, not what a fake accepts:
        the spilled files are gone, the emptied directories are gone, and nothing
        is reported as failed."""
        _serve(monkeypatch, _resolved())
        _a_row_is_created(monkeypatch)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(backend="service"), ctx=_ctx(), identity=_identity())
        assert workspace is not None
        spill_dir = sandboxes.root / "tool_output" / "run-1"
        spill_dir.mkdir(parents=True)
        (spill_dir / "call-1.0").write_text("payload")
        workspace.spills.append("tool_output/run-1/call-1.0")

        with caplog.at_level(logging.WARNING):
            await service.close(workspace)

        assert not (sandboxes.root / "tool_output").exists()
        assert not [r for r in caplog.records if r.message == "workspace_spill_prune_failed"]

    async def test_a_directory_another_run_still_uses_is_left_in_place(
        self, monkeypatch, mock_db_session, sandboxes, caplog
    ):
        """`rmdir` refusing a directory that still holds a concurrent run's spill
        is the right answer, and not the failure the warning is for."""
        _serve(monkeypatch, _resolved())
        _a_row_is_created(monkeypatch)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(backend="service"), ctx=_ctx(), identity=_identity())
        assert workspace is not None
        (sandboxes.root / "tool_output" / "run-1").mkdir(parents=True)
        (sandboxes.root / "tool_output" / "run-1" / "call-1.0").write_text("mine")
        (sandboxes.root / "tool_output" / "run-2").mkdir()
        (sandboxes.root / "tool_output" / "run-2" / "call-1.0").write_text("theirs")
        workspace.spills.append("tool_output/run-1/call-1.0")

        with caplog.at_level(logging.WARNING):
            await service.close(workspace)

        assert not (sandboxes.root / "tool_output" / "run-1").exists()
        assert (sandboxes.root / "tool_output" / "run-2" / "call-1.0").read_text() == "theirs"
        assert not [r for r in caplog.records if r.message == "workspace_spill_prune_failed"]

    @pytest.mark.skipif(os.geteuid() == 0, reason="root is never refused the rm")
    async def test_a_rm_the_shell_refuses_reaches_the_prune_warning(
        self, monkeypatch, mock_db_session, sandboxes, caplog
    ):
        """The regression a fake failure cannot catch: the exit status of the real
        `rm` has to reach the warning."""
        _serve(monkeypatch, _resolved())
        _a_row_is_created(monkeypatch)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(backend="service"), ctx=_ctx(), identity=_identity())
        assert workspace is not None
        locked = sandboxes.root / "tool_output" / "run-1"
        locked.mkdir(parents=True)
        spill = locked / "call-1.0"
        spill.write_text("payload")
        workspace.spills.append("tool_output/run-1/call-1.0")
        locked.chmod(0o555)

        try:
            with caplog.at_level(logging.WARNING):
                await service.close(workspace)
        finally:
            locked.chmod(0o755)

        assert spill.exists()
        [record] = [r for r in caplog.records if r.message == "workspace_spill_prune_failed"]
        assert record.handles == 1
        assert "Permission denied" in record.output


class TestASessionAcrossRuns:
    """A session is opened once, by name, and only ever attached to after.

    So a session purged on the host - its files swept by a TTL, the host
    rebuilt - is reported to the run that finds it gone, rather than replaced
    by an empty one under the same name that the agent would carry on in.
    """

    def _row_with(self, monkeypatch, mock_db_session, session_id: str | None) -> AsyncMock:
        row = _row(backend="service", session_id=session_id, connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "touch", AsyncMock(return_value=row))
        mock_db_session.get = AsyncMock(return_value=row)
        recorded = AsyncMock(return_value=row)
        monkeypatch.setattr(workspace_repo, "record_session", recorded)
        return recorded

    async def test_the_session_a_run_opened_is_recorded_for_the_next(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        _serve(monkeypatch, _resolved())
        recorded = self._row_with(monkeypatch, mock_db_session, None)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(backend="service"), ctx=_ctx(), identity=_identity())
        assert workspace is not None
        await workspace.workspace.write_text("notes.txt", "kept")
        await service.close(workspace)

        assert recorded.await_args.kwargs["session_id"] == workspace.scope_key

    async def test_a_run_that_opened_nothing_records_nothing(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """Nothing is on the host yet, so there is nothing for the next run to
        insist on attaching to."""
        _serve(monkeypatch, _resolved())
        recorded = self._row_with(monkeypatch, mock_db_session, None)
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(backend="service"), ctx=_ctx(), identity=_identity())
        await service.close(workspace)

        recorded.assert_not_awaited()

    async def test_a_recorded_session_is_attached_to_rather_than_opened(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        resolved = _resolved()
        _serve(monkeypatch, resolved)
        self._row_with(monkeypatch, mock_db_session, "xc-recorded")

        await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service"), ctx=_ctx(), identity=_identity()
        )

        assert sandboxes.attached == [
            WorkspaceRef(provider=f"sandboxd:{resolved.row.id}", id="xc-recorded")
        ]

    async def test_a_new_runtime_opens_a_session_rather_than_attaching_to_the_old_one(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """An agent moved to `desktop` kept attaching to its workbench container,
        which has no display, and failed every screenshot."""
        resolved = _resolved()
        _serve(monkeypatch, resolved)
        identity = _identity()
        old_key = scope_key(identity, "conversation", "service", resolved.row.id)
        recorded = _row(backend="service", session_id=old_key, connection_id=resolved.row.id)

        async def by_key(db, *, organization_id, scope_key):
            return recorded if scope_key == old_key else None

        monkeypatch.setattr(workspace_repo, "get_by_key", by_key)
        monkeypatch.setattr(workspace_repo, "touch", AsyncMock(return_value=recorded))
        monkeypatch.setattr(workspace_repo, "create", AsyncMock(return_value=_row()))
        service = SandboxWorkspaceService(mock_db_session)

        before = await service.open(_spec(backend="service"), ctx=_ctx(), identity=identity)
        after = await service.open(
            _spec(backend="service", runtime="desktop"), ctx=_ctx(), identity=identity
        )

        assert before is not None and after is not None
        assert before.scope_key == old_key
        assert after.scope_key != old_key
        # The first attaches to the recorded session; the second opens one.
        assert sandboxes.attached == [
            WorkspaceRef(provider=f"sandboxd:{resolved.row.id}", id=old_key),
            None,
        ]

    @pytest.mark.parametrize(
        ("runtime", "default_runtime"),
        [(None, None), ("workbench", None), (None, "workbench"), ("workbench", "desktop")],
    )
    async def test_every_way_of_reaching_the_default_runtime_keeps_one_key(
        self,
        monkeypatch,
        mock_db_session,
        sandboxes,
        runtime: str | None,
        default_runtime: str | None,
    ):
        """No runtime and the shipped default are one image on the allowlist this
        repository generates, and every workspace opened before the runtime was
        keyed was keyed as this - so naming the default orphans nothing."""
        resolved = _resolved(default_runtime=default_runtime)
        _serve(monkeypatch, resolved)
        self._row_with(monkeypatch, mock_db_session, None)
        identity = _identity()

        workspace = await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service", runtime=runtime), ctx=_ctx(), identity=identity
        )

        assert workspace is not None
        assert workspace.scope_key == scope_key(
            identity, "conversation", "service", resolved.row.id
        )

    async def test_the_connections_default_runtime_keys_like_the_specs(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """What the container is decides the key, not which level named it."""
        resolved = _resolved(default_runtime="desktop")
        _serve(monkeypatch, resolved)
        self._row_with(monkeypatch, mock_db_session, None)
        identity = _identity()

        workspace = await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service"), ctx=_ctx(), identity=identity
        )

        assert workspace is not None
        assert workspace.scope_key == scope_key(
            identity, "conversation", "service", resolved.row.id, "desktop"
        )

    def test_daytona_is_given_no_runtime_so_its_key_names_none(self):
        """It runs its own image whatever the spec says, so a runtime in its key
        would only move a workspace away from its files."""
        assert _keyed_runtime(SandboxConfig(runtime="desktop"), _resolved(kind="daytona")) is None

    def test_a_boxd_snapshot_named_like_the_default_alias_keys_by_its_name(self):
        """A boxd runtime is a snapshot, so one called `workbench` is not boxd's
        default image and must not reattach a machine started without it."""
        boxd = _resolved(kind="boxd", base_url=None)
        assert _keyed_runtime(SandboxConfig(runtime=CATALOG[0].alias), boxd) == CATALOG[0].alias
        assert _keyed_runtime(SandboxConfig(), boxd) is None

    async def test_a_purged_session_is_reported_rather_than_replaced(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        sandboxes.gone = True
        _serve(monkeypatch, _resolved())
        self._row_with(monkeypatch, mock_db_session, "xc-recorded")

        workspace = await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service"), ctx=_ctx(), identity=_identity()
        )

        assert workspace is not None
        with pytest.raises(WorkspaceUnavailableError):
            await workspace.workspace.write_text("notes.txt", "into an empty directory")
        assert not (sandboxes.root / "notes.txt").exists()

    async def test_a_service_of_another_version_is_not_reported_as_a_lost_session(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """A 404 from a service lacking the route reads as "gone" to the client
        (#2484). The session is alive, so it is not reported lost - but its ref is
        forgotten, because an older service answers an attach by ref with a 409
        while the session lives, and the next turn would fail on that instead."""
        from app.services import sandbox_workspace
        from app.services.sandboxd_compat import SandboxdVersionMismatchError

        sandboxes.gone = True
        mismatch = SandboxdVersionMismatchError(message="the service does not serve /run")
        explain = AsyncMock(return_value=mismatch)
        monkeypatch.setattr(sandbox_workspace, "explain_unavailable", explain)
        _serve(monkeypatch, _resolved())
        recorded = self._row_with(monkeypatch, mock_db_session, "xc-recorded")
        service = SandboxWorkspaceService(mock_db_session)

        workspace = await service.open(_spec(backend="service"), ctx=_ctx(), identity=_identity())

        assert workspace is not None
        assert isinstance(workspace.workspace, RecordingWorkspace)
        with pytest.raises(SandboxdVersionMismatchError):
            await workspace.workspace.write_text("notes.txt", "x")
        assert explain.await_args.kwargs["base_url"] == "http://sandboxd:8080"
        assert not workspace.workspace.lost
        assert workspace.workspace.mismatched

        await service.close(workspace)

        assert recorded.await_args.kwargs["session_id"] is None

    async def test_a_daytona_sandbox_found_gone_is_not_asked_about_a_version(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """Only `sandboxd` has an index to ask; Daytona's loss stays a loss."""
        from app.services import sandbox_workspace

        sandboxes.gone = True
        explain = AsyncMock()
        monkeypatch.setattr(sandbox_workspace, "explain_unavailable", explain)
        _serve(monkeypatch, _resolved(kind="daytona", base_url=None, token="dtn-live-key"))
        self._row_with(monkeypatch, mock_db_session, "dt-recorded")

        workspace = await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service"), ctx=_ctx(), identity=_identity()
        )

        assert workspace is not None
        assert isinstance(workspace.workspace, RecordingWorkspace)
        with pytest.raises(WorkspaceUnavailableError):
            await workspace.workspace.write_text("notes.txt", "x")
        explain.assert_not_awaited()
        assert workspace.workspace.lost

    async def test_the_model_is_told_its_files_are_gone(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """What the run reports: the console answers the tool call with the loss,
        so the agent says so instead of working on as if the files were there."""
        sandboxes.gone = True
        _serve(monkeypatch, _resolved())
        self._row_with(monkeypatch, mock_db_session, "xc-recorded")
        workspace = await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service"), ctx=_ctx(), identity=_identity()
        )
        assert workspace is not None
        answered: list[str] = []

        def model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            returns = [p for p in messages[-1].parts if isinstance(p, ToolReturnPart)]
            if returns:
                answered.append(str(returns[0].content))
                return ModelResponse(parts=[TextPart("done")])
            return ModelResponse(parts=[ToolCallPart("ls", {"path": "."})])

        await Agent(
            FunctionModel(model), capabilities=[build_workspace(include_execute=False)]
        ).run("what is there?", workspace=workspace.workspace)

        [listing] = answered
        assert "no longer exists" in listing

    async def test_a_conversation_deleted_mid_run_records_no_session(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """Its row went with it; there is nothing left to record a session on."""
        _serve(monkeypatch, _resolved())
        recorded = self._row_with(monkeypatch, mock_db_session, None)
        mock_db_session.get = AsyncMock(return_value=None)
        service = SandboxWorkspaceService(mock_db_session)
        workspace = await service.open(_spec(backend="service"), ctx=_ctx(), identity=_identity())
        assert workspace is not None
        await workspace.workspace.write_text("notes.txt", "kept")

        await service.close(workspace)

        recorded.assert_not_awaited()

    async def test_a_lost_session_is_forgotten_so_the_next_run_starts_afresh(
        self, monkeypatch, mock_db_session, sandboxes, caplog
    ):
        """The run that found it gone has reported it; the turn after should not
        hit it again. Nothing is pruned on a host that holds nothing."""
        sandboxes.gone = True
        _serve(monkeypatch, _resolved())
        recorded = self._row_with(monkeypatch, mock_db_session, "xc-recorded")
        service = SandboxWorkspaceService(mock_db_session)
        workspace = await service.open(_spec(backend="service"), ctx=_ctx(), identity=_identity())
        assert workspace is not None
        workspace.spills.append("tool_output/run-1/call-1.0")
        with pytest.raises(WorkspaceUnavailableError):
            await workspace.workspace.read_text("notes.txt")

        with caplog.at_level(logging.WARNING):
            await service.close(workspace)

        assert recorded.await_args.kwargs["session_id"] is None
        assert sandboxes.commands == []
        assert sandboxes.destroyed == []
        assert [r for r in caplog.records if r.message == "workspace_session_lost"]

    async def test_a_lost_daytona_sandbox_is_deleted_so_its_name_opens_afresh(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """A sandbox in `error` still holds the scope's name; left there, every
        later run would attach to it and be refused again."""
        sandboxes.gone = True
        _serve(monkeypatch, _resolved(kind="daytona", base_url=None, token="dtn-live-key"))
        self._row_with(monkeypatch, mock_db_session, "dt-recorded")
        service = SandboxWorkspaceService(mock_db_session)
        workspace = await service.open(_spec(backend="service"), ctx=_ctx(), identity=_identity())
        assert workspace is not None
        with pytest.raises(WorkspaceUnavailableError):
            await workspace.workspace.read_text("notes.txt")

        await service.close(workspace)

        assert sandboxes.destroyed == [WorkspaceRef(provider="daytona", id="dt-recorded")]

    async def test_a_lost_daytona_sandbox_that_cannot_be_deleted_is_logged(
        self, monkeypatch, mock_db_session, sandboxes, caplog
    ):
        sandboxes.gone = True
        sandboxes.unreachable = RuntimeError("daytona is down")
        _serve(monkeypatch, _resolved(kind="daytona", base_url=None, token="dtn-live-key"))
        recorded = self._row_with(monkeypatch, mock_db_session, "dt-recorded")
        service = SandboxWorkspaceService(mock_db_session)
        workspace = await service.open(_spec(backend="service"), ctx=_ctx(), identity=_identity())
        assert workspace is not None
        with pytest.raises(WorkspaceUnavailableError):
            await workspace.workspace.read_text("notes.txt")

        with caplog.at_level(logging.WARNING):
            await service.close(workspace)

        assert recorded.await_args.kwargs["session_id"] is None
        assert [r for r in caplog.records if r.message == "workspace_lost_sandbox_not_deleted"]


async def _committed(session: object) -> None:
    """What the request's session does after its commit: start what it deferred."""
    background.start_deferred(session)  # ty: ignore[invalid-argument-type]
    await background.drain()


class _Tombstones:
    """The tombstone repository and the session `_destroy_and_forget` opens, faked.

    Every purge writes a tombstone now (#2209), and a destroy that succeeds opens
    a session of its own to remove it. Faked for the whole module, so no purge
    test reaches for a real database from a background task, where a failure is
    only a log line.
    """

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.added: list[dict[str, object]] = []
        self.removed: list[UUID] = []
        self.postponed: list[tuple[UUID, int, datetime]] = []
        self.due: list[Any] = []

        async def add(_db: object, **fields: object) -> Any:
            self.added.append(fields)
            return MagicMock(id=uuid4(), **fields)

        async def remove(_db: object, pending_id: UUID) -> None:
            self.removed.append(pending_id)

        async def postpone(
            _db: object, pending_id: UUID, *, attempts: int, until: datetime
        ) -> None:
            self.postponed.append((pending_id, attempts, until))

        async def claim_due(_db: object, *, now: datetime, limit: int) -> list[Any]:
            return self.due[:limit]

        @asynccontextmanager
        async def session() -> AsyncGenerator[MagicMock]:
            yield MagicMock()

        repo = sandbox_workspace.pending_destroy_repo
        for name, fake in (
            ("add", add),
            ("remove", remove),
            ("postpone", postpone),
            ("claim_due", claim_due),
        ):
            monkeypatch.setattr(repo, name, fake)
        monkeypatch.setattr(sandbox_workspace, "get_db_context", session)


@pytest.fixture(autouse=True)
def tombstones(monkeypatch: pytest.MonkeyPatch) -> _Tombstones:
    return _Tombstones(monkeypatch)


def _conversation_holds(monkeypatch: pytest.MonkeyPatch, *rows: object) -> AsyncMock:
    monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=list(rows)))
    deleted = AsyncMock()
    monkeypatch.setattr(workspace_repo, "delete", deleted)
    return deleted


class TestDeletingAConversation:
    async def test_every_workspace_of_the_conversation_goes(self, monkeypatch, mock_db_session):
        deleted = _conversation_holds(monkeypatch, _row(), _row())

        count = await SandboxWorkspaceService(mock_db_session).purge_for_conversation(
            _ctx(), conversation_id=uuid4()
        )

        assert count == 2
        assert deleted.await_count == 2

    async def test_a_container_workspace_is_purged_on_the_service_too(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """The row would cascade away; the container would sit on the host."""
        resolved = _resolved()
        _serve(monkeypatch, resolved)
        _conversation_holds(
            monkeypatch, _row(backend="service", session_id="dc-1", connection_id=uuid4())
        )

        await SandboxWorkspaceService(mock_db_session).purge_for_conversation(
            _ctx(), conversation_id=uuid4()
        )
        # Nothing is destroyed until the deletion has committed.
        assert sandboxes.destroyed == []
        await _committed(mock_db_session)

        # By the session the row recorded, on the connection's own provider name.
        assert sandboxes.destroyed == [
            WorkspaceRef(provider=f"sandboxd:{resolved.row.id}", id="dc-1")
        ]

    async def test_a_daytona_sandbox_is_deleted_rather_than_left_running(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """It is billed to the organization and nothing else will end it.

        A container has `sandboxd`'s TTL under it; a cloud sandbox has only this.
        """
        _serve(monkeypatch, _resolved(kind="daytona", base_url=None, token="dtn-live-key"))
        deleted = _conversation_holds(
            monkeypatch, _row(backend="service", session_id="dt-1", connection_id=uuid4())
        )

        count = await SandboxWorkspaceService(mock_db_session).purge_for_conversation(
            _ctx(), conversation_id=uuid4()
        )

        assert count == 1
        deleted.assert_awaited_once()
        await _committed(mock_db_session)
        # The organization's own key, and the sandbox the row recorded.
        assert sandboxes.made[0]["config"].api_key == "dtn-live-key"
        assert sandboxes.destroyed == [WorkspaceRef(provider="daytona", id="dt-1")]

    @pytest.mark.parametrize("kind", ["docker", "daytona"])
    async def test_a_host_that_is_down_does_not_stop_the_deletion(
        self, monkeypatch, mock_db_session, sandboxes, kind, caplog
    ):
        """A provider having a bad day must not be the reason somebody cannot
        delete their own conversation; the workspace TTL is the net under a
        container, and the warning is what is left for a cloud sandbox."""
        sandboxes.unreachable = RuntimeError("connection refused")
        _serve(monkeypatch, _resolved(kind=kind))
        deleted = _conversation_holds(
            monkeypatch, _row(backend="service", session_id="dc-1", connection_id=uuid4())
        )

        count = await SandboxWorkspaceService(mock_db_session).purge_for_conversation(
            _ctx(), conversation_id=uuid4()
        )
        with caplog.at_level(logging.WARNING):
            await _committed(mock_db_session)

        assert count == 1
        deleted.assert_awaited_once()
        assert [r for r in caplog.records if r.message == "workspace_purge_failed"]

    async def test_a_deletion_that_rolls_back_leaves_the_sandbox_alone(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """Destroyed before the commit, a rollback would restore rows naming
        files that no longer exist."""
        _serve(monkeypatch, _resolved())
        _conversation_holds(
            monkeypatch, _row(backend="service", session_id="dc-1", connection_id=uuid4())
        )

        await SandboxWorkspaceService(mock_db_session).purge_for_conversation(
            _ctx(), conversation_id=uuid4()
        )
        background.discard_deferred(mock_db_session)
        await background.drain()

        assert sandboxes.destroyed == []

    async def test_a_connection_deleted_since_does_not_stop_the_deletion(
        self, monkeypatch, mock_db_session
    ):
        """`SET NULL` makes this reachable: the host was forgotten, the row that
        records what an agent did on it was not. Deleting the chat still works."""
        _serve(monkeypatch, BadRequestError(message="that connection no longer exists"))
        deleted = _conversation_holds(
            monkeypatch, _row(backend="service", session_id="dc-1", connection_id=uuid4())
        )

        count = await SandboxWorkspaceService(mock_db_session).purge_for_conversation(
            _ctx(), conversation_id=uuid4()
        )

        assert count == 1
        deleted.assert_awaited_once()

    async def test_a_container_connection_with_no_address_is_not_called(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """A client with no address would post the organization's service token
        at whatever an empty base URL resolves to, so a row with no address is
        left alone and the workspace row still goes."""
        _serve(monkeypatch, _resolved(base_url=None))
        deleted = _conversation_holds(
            monkeypatch, _row(backend="service", session_id="dc-1", connection_id=uuid4())
        )

        count = await SandboxWorkspaceService(mock_db_session).purge_for_conversation(
            _ctx(), conversation_id=uuid4()
        )

        assert count == 1
        deleted.assert_awaited_once()
        assert sandboxes.made == []

    async def test_a_state_workspace_needs_no_service_call(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        _conversation_holds(monkeypatch, _row())

        assert (
            await SandboxWorkspaceService(mock_db_session).purge_for_conversation(
                _ctx(), conversation_id=uuid4()
            )
            == 1
        )
        assert sandboxes.made == []

    async def test_a_workspace_whose_host_was_forgotten_is_still_deleted(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        """No `connection_id` left means nothing to ask, not a failure."""
        _conversation_holds(
            monkeypatch, _row(backend="service", session_id="dc-1", connection_id=None)
        )

        assert (
            await SandboxWorkspaceService(mock_db_session).purge_for_conversation(
                _ctx(), conversation_id=uuid4()
            )
            == 1
        )
        assert sandboxes.made == []


class TestShowingTheFilesToAPerson:
    """Listing and reading, which the conversation routes proxy.

    No sandbox is started for a container-backed workspace: the files are read
    off the volume the service keeps, which is what makes a conversation from
    last week list its files at all after its session was reaped.
    """

    async def test_a_file_is_read_as_its_own_text_and_not_the_models(
        self, monkeypatch, mock_db_session
    ):
        """The viewer gets the file. The backend's `read` gets a model.

        `StateBackend.read` numbers every line - "read a slice of a file with line
        numbers", six columns and a tab - and caps at two thousand with
        "... (N more lines)" after them. That is for an agent citing a line it wants
        to edit. Served to a person it was three bugs at once: Source could not be
        copied, an HTML preview rendered the numbers as page content because the
        iframe is handed this text verbatim, and a long file was silently cut with
        nothing on the response saying so.
        """
        lines = ["<!DOCTYPE html>", '<html lang="pl">', "<body>Hola</body>", "</html>"]
        page = "\n".join(lines)
        row = _row(backend="state", files={"/uploads/mockup.html": {"content": lines}})
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))

        text = await SandboxWorkspaceService(mock_db_session).read_file_of(
            _ctx(), row.id, path="/uploads/mockup.html"
        )

        assert text == page
        assert "\t" not in (text or "")

    async def test_a_file_whose_bytes_are_not_text_says_so(self, monkeypatch, mock_db_session):
        """Rather than replacement characters, which read as a corrupted file. The
        text route is reached by a caller that decided the suffix looks textual, and
        a suffix is a guess."""
        row = _row(backend="state", files={"/uploads/x.txt": {"content": ["ok"]}})
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(
            SandboxWorkspaceService, "_state_bytes", staticmethod(lambda row, path: b"\xff\xfe\x00")
        )

        with pytest.raises(BadRequestError, match="not text"):
            await SandboxWorkspaceService(mock_db_session).read_file_of(
                _ctx(), row.id, path="/uploads/x.txt"
            )

    async def test_a_conversation_with_no_workspace_lists_nothing(
        self, monkeypatch, mock_db_session
    ):
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[]))
        # Not in a project either, so there is no project's to fall back on.
        mock_db_session.scalar = AsyncMock(return_value=None)

        found = await SandboxWorkspaceService(mock_db_session).listing(
            _ctx(), conversation_id=uuid4()
        )

        assert found is None

    async def test_a_state_workspace_lists_what_it_holds(self, monkeypatch, mock_db_session):
        stored = StateBackend()
        stored.write_bytes("/uploads/report.csv", b"month,total")
        monkeypatch.setattr(
            workspace_repo,
            "list_for_conversation",
            AsyncMock(return_value=[_row(files=dict(stored.files))]),
        )

        found = await SandboxWorkspaceService(mock_db_session).listing(
            _ctx(), conversation_id=uuid4()
        )

        assert found is not None
        _, contents = found
        assert [entry["path"] for entry in contents.entries] == ["/uploads/report.csv"]
        assert contents.unreadable_reason is None

    async def test_a_state_file_is_read_back(self, monkeypatch, mock_db_session):
        stored = StateBackend()
        stored.write_bytes("/uploads/report.csv", b"month,total")
        monkeypatch.setattr(
            workspace_repo,
            "list_for_conversation",
            AsyncMock(return_value=[_row(files=dict(stored.files))]),
        )

        text = await SandboxWorkspaceService(mock_db_session).read_text(
            _ctx(), conversation_id=uuid4(), path="/uploads/report.csv"
        )

        assert text is not None
        assert "month,total" in text

    async def test_reading_by_id_a_path_a_host_did_not_list_is_nothing(
        self, monkeypatch, mock_db_session
    ):
        """The text path answers the same way the byte path does, from the listing -
        and only for a workspace kept on a host, because a stored one has `exists`."""
        from pydantic_ai_backends import remote as remote_module

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                return [{"path": "/run.py", "size": 8, "is_dir": False}]

            def read(self, session_id, path):
                raise AssertionError("the listing should have answered first")

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        assert (
            await SandboxWorkspaceService(mock_db_session).read_file_of(
                _ctx(), row.id, path="/typo.py"
            )
            is None
        )

    async def test_a_path_that_is_not_there_reads_as_nothing(self, monkeypatch, mock_db_session):
        monkeypatch.setattr(
            workspace_repo, "list_for_conversation", AsyncMock(return_value=[_row(files={})])
        )

        assert (
            await SandboxWorkspaceService(mock_db_session).read_text(
                _ctx(), conversation_id=uuid4(), path="/nope.txt"
            )
            is None
        )

    async def test_reading_from_a_conversation_with_no_workspace_is_nothing(
        self, monkeypatch, mock_db_session
    ):
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[]))
        # Not in a project either, so there is no project's to fall back on.
        mock_db_session.scalar = AsyncMock(return_value=None)

        assert (
            await SandboxWorkspaceService(mock_db_session).read_text(
                _ctx(), conversation_id=uuid4(), path="/a.txt"
            )
            is None
        )

    async def test_a_container_workspace_is_read_off_the_host_volume(
        self, monkeypatch, mock_db_session
    ):
        from pydantic_ai_backends import remote as remote_module

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                return [{"path": "/workspace/run.py", "size": 12, "is_dir": False}]

            # `read_bytes`, not `read`: the viewer is served the file's own text,
            # decoded from bytes. `read` numbers the lines for a model.
            def read_bytes(self, session_id, path):
                return b"print(1)"

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        monkeypatch.setattr(
            workspace_repo,
            "list_for_conversation",
            AsyncMock(
                return_value=[_row(backend="service", session_id="dc-1", connection_id=uuid4())]
            ),
        )
        service = SandboxWorkspaceService(mock_db_session)

        found = await service.listing(_ctx(), conversation_id=uuid4())
        text = await service.read_text(_ctx(), conversation_id=uuid4(), path="/workspace/run.py")

        assert found is not None
        assert found[1].entries[0]["path"] == "/workspace/run.py"
        assert text == "print(1)"

    async def test_a_host_that_cannot_be_read_says_so_instead_of_looking_empty(
        self, monkeypatch, mock_db_session
    ):
        """An empty folder is what a user believes, and a 500 said nothing at all -
        the panel showed "an unexpected error occurred" beside "nothing yet", which
        is two wrong answers at once. The commonest cause is not even a fault: a
        service with no `workspace_root` keeps nothing on disk, so its files exist
        only while a sandbox runs."""
        from pydantic_ai_backends import remote as remote_module

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                raise RuntimeError("This service keeps no workspaces on disk.")

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        monkeypatch.setattr(
            workspace_repo,
            "list_for_conversation",
            AsyncMock(
                return_value=[_row(backend="service", session_id="dc-1", connection_id=uuid4())]
            ),
        )

        found = await SandboxWorkspaceService(mock_db_session).listing(
            _ctx(), conversation_id=uuid4()
        )

        assert found is not None
        _, contents = found
        assert contents.entries == []
        # The service's own detail is kept: it names the setting, which is the
        # difference between an operator fixing this and filing a bug against us.
        assert "keeps no workspaces on disk" in (contents.unreadable_reason or "")

    async def test_a_file_on_a_host_that_cannot_be_read_is_refused_not_reported_missing(
        self, monkeypatch, mock_db_session
    ):
        """A 404 would say the file is not there. It is; this host cannot serve it."""
        from pydantic_ai_backends import remote as remote_module

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                return []

            def read(self, session_id, path):
                raise RuntimeError("This service keeps no workspaces on disk.")

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        monkeypatch.setattr(
            workspace_repo,
            "list_for_conversation",
            AsyncMock(
                return_value=[_row(backend="service", session_id="dc-1", connection_id=uuid4())]
            ),
        )

        with pytest.raises(BadRequestError) as refused:
            await SandboxWorkspaceService(mock_db_session).read_text(
                _ctx(), conversation_id=uuid4(), path="/workspace/run.py"
            )

        assert "could not be read" in refused.value.message

    async def test_a_daytona_workspace_keeps_no_volume_of_ours_to_list(
        self, monkeypatch, mock_db_session
    ):
        """Its files live on their account, so "none here" is the true answer -
        and it must not be confused with the service being misconfigured."""
        _serve(monkeypatch, _resolved(kind="daytona", base_url=None))
        monkeypatch.setattr(
            workspace_repo,
            "list_for_conversation",
            AsyncMock(
                return_value=[_row(backend="service", session_id="dt-1", connection_id=uuid4())]
            ),
        )
        service = SandboxWorkspaceService(mock_db_session)

        found = await service.listing(_ctx(), conversation_id=uuid4())

        assert found is not None
        assert found[1].entries == []
        assert found[1].unreadable_reason is None
        assert await service.read_text(_ctx(), conversation_id=uuid4(), path="/a.txt") is None

    async def test_a_workspace_whose_host_was_forgotten_lists_nothing(
        self, monkeypatch, mock_db_session
    ):
        """The row survives a deleted connection on purpose - it records what an
        agent did - and browsing it answers "no files" rather than failing."""
        monkeypatch.setattr(
            workspace_repo,
            "list_for_conversation",
            AsyncMock(
                return_value=[_row(backend="service", session_id="dc-1", connection_id=None)]
            ),
        )
        service = SandboxWorkspaceService(mock_db_session)

        found = await service.listing(_ctx(), conversation_id=uuid4())

        assert found is not None
        assert found[1].entries == []
        assert found[1].unreadable_reason is None
        assert await service.read_text(_ctx(), conversation_id=uuid4(), path="/a.txt") is None


class TestBrowsingEveryWorkspace:
    """The operator view, which addresses a workspace by its own id.

    Not through a conversation, because two of the four scopes have none to be
    addressed through: a `run` workspace never had one and an `agent` one belongs
    to every conversation the agent ever answered.
    """

    async def test_a_listing_names_the_agent_rather_than_its_id(self, monkeypatch, mock_db_session):
        """A table of hex strings would make the client fetch the agents to render
        it, which is a round trip per page to say something we already know."""
        from app.repositories import agent as agent_repo

        row = _row()
        agent = MagicMock(id=row.agent_id)
        agent.name = "Analyst"
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={row.agent_id: agent}))
        _no_conversations(monkeypatch)

        [overview] = await SandboxWorkspaceService(mock_db_session).visible_to(_ctx())

        assert overview.row is row
        assert overview.agent_name == "Analyst"

    async def test_a_workspace_of_a_deleted_agent_still_lists(self, monkeypatch, mock_db_session):
        """`SET NULL` is not used on `agent_id` - it cascades - but a row can
        outlive the lookup by a moment, and a listing that raised over it would
        hide every other workspace in the organization."""
        from app.repositories import agent as agent_repo

        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[_row()]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        [overview] = await SandboxWorkspaceService(mock_db_session).visible_to(_ctx())

        assert overview.agent_name == "a deleted agent"

    async def test_an_organization_with_no_workspaces_asks_for_no_agents(
        self, monkeypatch, mock_db_session
    ):
        from app.repositories import agent as agent_repo

        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[]))
        looked_up = AsyncMock()
        monkeypatch.setattr(agent_repo, "get_many", looked_up)

        assert await SandboxWorkspaceService(mock_db_session).visible_to(_ctx()) == []
        looked_up.assert_not_called()

    @pytest.mark.security
    @pytest.mark.parametrize("directory", [True, False])
    async def test_a_user_scoped_workspace_names_its_owner(
        self, monkeypatch, mock_db_session, directory: bool
    ):
        """Whose files these are, which `owner_label` does not answer: that one
        says the *scope* - "Your files for this agent" - so a column drawing it
        under an Owner heading names nobody (#137)."""
        from dataclasses import replace

        from app.repositories import agent as agent_repo
        from app.repositories import member as member_repo

        owner = uuid4()
        row = _row(scope="user", owner_ref=str(owner))
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        lookup = AsyncMock(return_value={owner: "nina@example.com"})
        monkeypatch.setattr(member_repo, "get_emails_for_users", lookup)
        _no_conversations(monkeypatch)
        ctx = _ctx()
        if not directory:
            ctx = replace(ctx, api_key_id=uuid4(), key_scopes=frozenset())

        [overview] = await SandboxWorkspaceService(mock_db_session).visible_to(ctx)
        assert overview.owner_name == ("nina@example.com" if directory else None)
        if not directory:
            lookup.assert_not_awaited()

    async def test_an_owner_with_no_account_here_is_named_by_their_platform_id(
        self, monkeypatch, mock_db_session
    ):
        """`owner_ref` is a string, and a Slack-sourced workspace's owner is a
        platform id rather than an account (#131). It is the answer rather than a
        failed lookup - and the table draws it as words, never as a link."""
        from app.repositories import agent as agent_repo
        from app.repositories import member as member_repo

        row = _row(scope="user", owner_ref="slack:U024BE7LH")
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        asked = AsyncMock(return_value={})
        monkeypatch.setattr(member_repo, "get_emails_for_users", asked)
        _no_conversations(monkeypatch)

        [overview] = await SandboxWorkspaceService(mock_db_session).visible_to(_ctx())

        assert overview.owner_name == "slack:U024BE7LH"
        # Nothing to look up: the ref is not an id, so no user ids are asked for.
        assert asked.await_args.kwargs["user_ids"] == []

    async def test_an_id_nobody_in_this_organization_holds_names_nobody(
        self, monkeypatch, mock_db_session
    ):
        """Naming a stranger's email off an id is the one read this listing must
        not do, so an unresolved account says nothing rather than showing the id."""
        from app.repositories import agent as agent_repo
        from app.repositories import member as member_repo

        row = _row(scope="user", owner_ref=str(uuid4()))
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        monkeypatch.setattr(member_repo, "get_emails_for_users", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        [overview] = await SandboxWorkspaceService(mock_db_session).visible_to(_ctx())

        assert overview.owner_name is None

    async def test_a_workspace_nobody_owns_asks_for_no_emails(self, monkeypatch, mock_db_session):
        """Three of the four scopes have no owner - only `user` records one - so
        the ordinary listing pays no query for this at all."""
        from app.repositories import agent as agent_repo
        from app.repositories import member as member_repo

        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[_row()]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        asked = AsyncMock(return_value={})
        monkeypatch.setattr(member_repo, "get_emails_for_users", asked)
        _no_conversations(monkeypatch)

        [overview] = await SandboxWorkspaceService(mock_db_session).visible_to(_ctx())

        assert overview.owner_name is None
        asked.assert_not_called()

    async def test_the_conversation_behind_a_workspace_is_named(self, monkeypatch, mock_db_session):
        """A table of conversation ids is a table nobody can read, and "which chat
        are these files from" is the first question asked of one."""
        from app.repositories import agent as agent_repo
        from app.repositories import conversation as conversation_repo

        row = _row(scope="conversation", conversation_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        monkeypatch.setattr(
            conversation_repo,
            "titles_for",
            AsyncMock(
                return_value={
                    row.conversation_id: conversation_repo.ConversationHead(
                        "Refund policy", uuid4()
                    )
                }
            ),
        )
        monkeypatch.setattr(conversation_repo, "count_by_agent", AsyncMock(return_value={}))

        [overview] = await SandboxWorkspaceService(mock_db_session).visible_to(_ctx())

        assert overview.conversation_title == "Refund policy"
        assert overview.conversations == 1

    async def test_the_chat_link_is_offered_to_the_conversations_owner_and_nobody_else(
        self, monkeypatch, mock_db_session
    ):
        """The chat page lists its owner's threads, so anybody else's link would
        land on an empty sidebar dressed as the conversation - the same rule the
        run table follows."""
        from app.repositories import agent as agent_repo
        from app.repositories import conversation as conversation_repo

        owner = _ctx()
        row = _row(scope="conversation", conversation_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        monkeypatch.setattr(
            conversation_repo,
            "titles_for",
            AsyncMock(
                return_value={
                    row.conversation_id: conversation_repo.ConversationHead(
                        "Refund policy", owner.user_id
                    )
                }
            ),
        )
        monkeypatch.setattr(conversation_repo, "count_by_agent", AsyncMock(return_value={}))

        [mine] = await SandboxWorkspaceService(mock_db_session).visible_to(owner)
        [theirs] = await SandboxWorkspaceService(mock_db_session).visible_to(_ctx())

        assert mine.conversation_is_callers is True
        assert theirs.conversation_is_callers is False

    async def test_the_agents_face_travels_with_its_name(self, monkeypatch, mock_db_session):
        """Resolved server-side like the name, because the reader of this listing
        may not hold agents:view to ask the agent list - and a deleted agent has
        neither a name nor a face."""
        from app.repositories import agent as agent_repo
        from app.repositories import conversation as conversation_repo

        with_face = _row(scope="agent", conversation_id=None)
        orphaned = _row(scope="agent", conversation_id=None)
        agent = MagicMock()
        agent.name = "Support agent"
        agent.has_avatar = True
        agent.avatar_color = 4
        monkeypatch.setattr(
            workspace_repo, "list_for_reader", AsyncMock(return_value=[with_face, orphaned])
        )
        monkeypatch.setattr(
            agent_repo, "get_many", AsyncMock(return_value={with_face.agent_id: agent})
        )
        monkeypatch.setattr(conversation_repo, "titles_for", AsyncMock(return_value={}))
        monkeypatch.setattr(conversation_repo, "count_by_agent", AsyncMock(return_value={}))

        [first, second] = await SandboxWorkspaceService(mock_db_session).visible_to(_ctx())

        assert first.agent_has_avatar is True
        assert second.agent_has_avatar is False
        assert (first.agent_avatar_color, second.agent_avatar_color) == (4, None)
        assert second.agent_name == "a deleted agent"

    async def test_a_shared_workspace_says_how_many_chats_reach_it(
        self, monkeypatch, mock_db_session
    ):
        """Under `agent` scope one workspace is shared by everybody who talks to
        that agent, and the number is the difference between "my files" and
        "everybody's"."""
        from app.repositories import agent as agent_repo
        from app.repositories import conversation as conversation_repo

        row = _row(scope="agent", conversation_id=None)
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        monkeypatch.setattr(conversation_repo, "titles_for", AsyncMock(return_value={}))
        counted = AsyncMock(return_value={row.agent_id: 12})
        monkeypatch.setattr(conversation_repo, "count_by_agent", counted)

        [overview] = await SandboxWorkspaceService(mock_db_session).visible_to(_ctx())

        assert overview.conversations == 12
        assert overview.access_label == "Everybody who talks to this agent"

    async def test_a_run_scoped_workspace_counts_nobody(self, monkeypatch, mock_db_session):
        """It is deleted when the run ends, so there is no chat to reach it - and
        counting the agent's conversations would claim twelve people can see files
        that no longer exist."""
        from app.repositories import agent as agent_repo
        from app.repositories import conversation as conversation_repo

        monkeypatch.setattr(
            workspace_repo,
            "list_for_reader",
            AsyncMock(return_value=[_row(scope="run", conversation_id=None)]),
        )
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        counted = AsyncMock(return_value={})
        monkeypatch.setattr(conversation_repo, "titles_for", AsyncMock(return_value={}))
        monkeypatch.setattr(conversation_repo, "count_by_agent", counted)

        [overview] = await SandboxWorkspaceService(mock_db_session).visible_to(_ctx())

        assert overview.conversations == 0
        counted.assert_not_called()

    async def test_the_files_of_one_workspace_come_back_with_its_row(
        self, monkeypatch, mock_db_session
    ):
        stored = StateBackend()
        stored.write_bytes("/uploads/report.csv", b"month,total")
        row = _row(files=dict(stored.files))
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        found, contents = await SandboxWorkspaceService(mock_db_session).files_of(_ctx(), row.id)

        assert found is row
        assert [entry["path"] for entry in contents.entries] == ["/uploads/report.csv"]

    async def test_another_organizations_workspace_reads_as_missing(
        self, monkeypatch, mock_db_session
    ):
        """Not "forbidden": a probeable id is how somebody maps which workspaces
        exist in the organizations they are not in."""
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=None))

        with pytest.raises(NotFoundError):
            await SandboxWorkspaceService(mock_db_session).files_of(_ctx(), uuid4())

    async def test_one_file_is_read_out_of_it(self, monkeypatch, mock_db_session):
        stored = StateBackend()
        stored.write_bytes("/uploads/report.csv", b"month,total")
        row = _row(files=dict(stored.files))
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        text = await SandboxWorkspaceService(mock_db_session).read_file_of(
            _ctx(), row.id, path="/uploads/report.csv"
        )

        assert text is not None
        assert "month,total" in text

    async def test_a_path_that_is_not_in_it_reads_as_nothing(self, monkeypatch, mock_db_session):
        row = _row(files={})
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))

        assert (
            await SandboxWorkspaceService(mock_db_session).read_file_of(
                _ctx(), row.id, path="/nope.txt"
            )
            is None
        )


class TestWhoseWorkspaceItIs:
    """A user seeing a file they never created should be able to find out why."""

    @pytest.mark.parametrize(
        ("scope", "expected"),
        [
            ("conversation", "This conversation"),
            ("user", "Your files for this agent"),
            ("agent", "Shared by everyone who uses this agent"),
            ("run", "This run only"),
        ],
    )
    def test_the_label_names_the_scope_in_words(self, scope: str, expected: str):
        from app.services.sandbox_workspace import owner_label

        assert owner_label(_row(scope=scope)) == expected

    @pytest.mark.parametrize(
        ("scope", "expected"),
        [
            ("conversation", "Whoever is in that conversation"),
            ("user", "One person, in this agent only"),
            ("agent", "Everybody who talks to this agent"),
            ("channel", "Everybody in that chat"),
            ("run", "Nobody - it is deleted when the run ends"),
        ],
    )
    def test_access_says_the_consequence_rather_than_the_mechanism(self, scope: str, expected: str):
        """`owner_label` addresses whoever is in the chat; this addresses somebody
        auditing a table of files, and "agent" does not tell them whether the file
        in front of them is one person's or the whole team's."""
        from app.services.sandbox_workspace import access_label

        assert access_label(_row(scope=scope)) == expected


class TestCountingTheFilesInEachWorkspace:
    """What a listing can say about size without paying for every host.

    A stored workspace's files are a column of the row the listing already read, so
    counting them is arithmetic. A container's are on its host, and reading them is
    a round trip *per workspace* - which is why the default listing counts the first
    kind and leaves the second to a caller who asked.
    """

    async def test_a_stored_workspace_is_counted_without_being_asked(
        self, monkeypatch, mock_db_session
    ):
        from app.repositories import agent as agent_repo

        stored = StateBackend()
        stored.write_bytes("/report.csv", b"a,b\n1,2")
        stored.write_bytes("/notes.md", b"hello")
        row = _row(files=dict(stored.files))
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)
        service = SandboxWorkspaceService(mock_db_session)

        overviews = await service.visible_to(_ctx())
        counted = await service.measured(_ctx(), overviews, hosts=False)

        files, size = counted.counts[row.id]
        assert files == 2
        assert size > 0
        assert counted.measured == 1

    async def test_a_container_is_left_alone_until_somebody_asks(
        self, monkeypatch, mock_db_session
    ):
        """A round trip per workspace, on a page nobody has asked a question of."""
        from app.repositories import agent as agent_repo

        row = _row(backend="service", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)
        service = SandboxWorkspaceService(mock_db_session)
        service.connections = MagicMock(
            resolve=AsyncMock(side_effect=AssertionError("the host must not be asked"))
        )

        overviews = await service.visible_to(_ctx())
        counted = await service.measured(_ctx(), overviews, hosts=False)

        assert counted.counts == {}
        assert counted.measured == 0

    async def test_a_host_that_will_not_answer_is_counted_not_dropped(
        self, monkeypatch, mock_db_session
    ):
        """A workspace quietly skipped reads as a workspace holding no files, which
        is the one answer nobody can tell from the truth."""
        from app.repositories import agent as agent_repo

        row = _row(backend="service", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)
        service = SandboxWorkspaceService(mock_db_session)
        service.connections = MagicMock(
            resolve=AsyncMock(side_effect=RuntimeError("the host is down"))
        )

        overviews = await service.visible_to(_ctx())
        counted = await service.measured(_ctx(), overviews, hosts=True)

        assert counted.counts == {}
        assert counted.unreadable == 1

    async def test_measuring_stops_at_the_bound_and_says_so(self, monkeypatch, mock_db_session):
        """Twenty-five round trips is already a slow request; two hundred is a page
        that times out."""
        from app.repositories import agent as agent_repo

        rows = [_row(backend="service", connection_id=uuid4()) for _ in range(3)]
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=rows))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)
        service = SandboxWorkspaceService(mock_db_session)
        service.connections = MagicMock(resolve=AsyncMock(side_effect=RuntimeError("down")))

        overviews = await service.visible_to(_ctx())
        counted = await service.measured(_ctx(), overviews, hosts=True, limit=2)

        assert counted.unreadable == 2
        assert counted.truncated is True


class TestWalkingAHostsDirectories:
    """The listing reads every level, not only the root.

    The archive's `ls` lists *one* directory, and it was called once - so a
    workspace whose files are all under `uploads/` reported a single directory entry
    and nothing else. The folder opened empty in the browser, the file count read
    zero, and the files appeared only in the flat view of a *stored* workspace,
    where the paths come out of a JSONB column whole.
    """

    @staticmethod
    def _archive(monkeypatch, tree: dict[str, list[dict[str, object]]], asked: list[str]):
        from pydantic_ai_backends import remote as remote_module

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                asked.append(path)
                return tree.get(path, [])

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)

    async def test_a_file_under_a_folder_is_listed(self, monkeypatch, mock_db_session):
        asked: list[str] = []
        self._archive(
            monkeypatch,
            {
                ".": [{"path": "uploads", "name": "uploads", "is_dir": True, "size": None}],
                "uploads": [
                    {"path": "uploads/book.pdf", "name": "book.pdf", "is_dir": False, "size": 9}
                ],
            },
            asked,
        )
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="xc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        found = await SandboxWorkspaceService(mock_db_session).listing(
            _ctx(), conversation_id=uuid4()
        )

        assert found is not None
        _, contents = found
        assert [str(entry.get("path")) for entry in contents.entries] == [
            "uploads",
            "uploads/book.pdf",
        ]
        assert asked == [".", "uploads"]

    async def test_it_stops_at_the_depth_a_workspace_ever_reaches(
        self, monkeypatch, mock_db_session
    ):
        """A directory is a round trip, and a host holding somebody's checkout must
        not turn one workspace into a thousand of them."""
        asked: list[str] = []
        deep = {
            ".": [{"path": "d0", "name": "d0", "is_dir": True, "size": None}],
            **{
                f"d{n}": [{"path": f"d{n + 1}", "name": f"d{n + 1}", "is_dir": True, "size": None}]
                for n in range(12)
            },
        }
        self._archive(monkeypatch, deep, asked)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="xc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        found = await SandboxWorkspaceService(mock_db_session).listing(
            _ctx(), conversation_id=uuid4()
        )

        assert len(asked) == 6
        # The sixth level holds a directory this will not open, so what is on the
        # page is not what the workspace holds - and the page has to be able to
        # say so.
        assert found is not None
        assert found[1].truncated is True

    async def test_it_stops_at_the_number_of_rows_a_page_can_hold(
        self, monkeypatch, mock_db_session, caplog
    ):
        """A host holding somebody's `node_modules` must not turn one workspace into
        ten thousand rows on a page about twenty-five of them."""
        from app.services.sandbox_workspace import _MAX_LISTED_ENTRIES

        asked: list[str] = []
        wide = {
            ".": [
                {"path": f"f{n}", "name": f"f{n}", "is_dir": False, "size": 1}
                for n in range(_MAX_LISTED_ENTRIES + 50)
            ]
        }
        self._archive(monkeypatch, wide, asked)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="xc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        found = await SandboxWorkspaceService(mock_db_session).listing(
            _ctx(), conversation_id=uuid4()
        )

        assert found is not None
        _, contents = found
        assert len(contents.entries) == _MAX_LISTED_ENTRIES
        # And it says so, twice over: to the reader of the page, and to whoever
        # reads the logs. A cap nothing records is a list somebody takes for the
        # whole of what the workspace holds.
        assert contents.truncated is True
        assert "workspace_listing_truncated" in caplog.text

    async def test_one_unreadable_folder_does_not_lose_the_workspace(
        self, monkeypatch, mock_db_session
    ):
        """A subdirectory that refuses is skipped; the root's refusal is the host's.

        Walking every level made every level able to fail the whole listing, so a
        single directory the agent chmod'ed away would report a workspace nobody
        can read - where before the walk it reported the root's files. What it
        held is missing from the page, so the listing says it is incomplete.
        """
        from pydantic_ai_backends import remote as remote_module

        tree: dict[str, list[dict[str, object]]] = {
            ".": [
                {"path": "notes.md", "name": "notes.md", "is_dir": False, "size": 4},
                {"path": "locked", "name": "locked", "is_dir": True, "size": None},
            ]
        }

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                if path == "locked":
                    raise RuntimeError("permission denied")
                return tree.get(path, [])

            def close(self):
                pass

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="xc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        found = await SandboxWorkspaceService(mock_db_session).listing(
            _ctx(), conversation_id=uuid4()
        )

        assert found is not None
        _, contents = found
        assert contents.unreadable_reason is None
        assert contents.truncated is True
        assert [str(entry.get("path")) for entry in contents.entries] == ["notes.md", "locked"]

    async def test_a_root_that_refuses_is_still_the_hosts_failure(
        self, monkeypatch, mock_db_session
    ):
        from pydantic_ai_backends import remote as remote_module

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                raise RuntimeError("workspace_root is not set")

            def close(self):
                pass

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="xc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        found = await SandboxWorkspaceService(mock_db_session).listing(
            _ctx(), conversation_id=uuid4()
        )

        assert found is not None
        _, contents = found
        assert contents.entries == []
        assert contents.unreadable_reason is not None
        assert "workspace_root" in contents.unreadable_reason


class TestAHostsReasonReadsAsASentence:
    """The host answers an error as FastAPI's JSON; a person is shown its detail."""

    @pytest.mark.parametrize(
        ("raised", "said"),
        [
            (
                WorkspaceArchiveError('{"detail":"File is 9437184 bytes, over the read limit"}'),
                "File is 9437184 bytes, over the read limit",
            ),
            (
                WorkspaceArchiveError("Could not reach the sandbox service"),
                "Could not reach the sandbox service",
            ),
            (WorkspaceArchiveError('{"detail":[{"msg":"bad"}]}'), '{"detail":[{"msg":"bad"}]}'),
            (WorkspaceArchiveError('["no detail"]'), '["no detail"]'),
            (WorkspaceArchiveError(""), "WorkspaceArchiveError"),
        ],
    )
    def test_the_detail_is_kept_and_the_wrapping_dropped(self, raised, said):
        assert sandbox_workspace._reason(raised) == f"This host's files could not be read. {said}"


class TestDrawingAHostsImages:
    """A container-backed image is a picture on its tile, not a grey glyph.

    A stored image arrives base64 in the document the listing already read, so
    drawing it costs nothing. A host's is a `read_bytes` for that one file, which
    is why this is bounded and why the size is checked before the fetch.
    """

    @staticmethod
    def _png(size: tuple[int, int] = (8, 8)) -> bytes:
        from io import BytesIO

        from PIL import Image

        out = BytesIO()
        Image.new("RGB", size, "red").save(out, format="PNG")
        return out.getvalue()

    def _host(self, monkeypatch, entries, bytes_by_path, read: list[str]):
        from pydantic_ai_backends import remote as remote_module

        png = self._png()

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                return entries if path == "." else []

            def read_bytes(self, session_id, file_path):
                read.append(file_path)
                return bytes_by_path.get(file_path, png)

            def close(self):
                pass

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)

    async def test_an_image_on_a_host_is_scaled_for_its_tile(self, monkeypatch, mock_db_session):
        from app.repositories import agent as agent_repo

        read: list[str] = []
        self._host(
            monkeypatch,
            [{"path": "chart.png", "name": "chart.png", "is_dir": False, "size": 120}],
            {},
            read,
        )
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="xc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        [file] = listing.files
        assert file.thumbnail is not None
        assert file.thumbnail.startswith("data:image/webp;base64,")
        assert read == ["chart.png"]

    async def test_a_file_that_is_not_an_image_is_never_fetched(self, monkeypatch, mock_db_session):
        """The suffix decides before anything is read: a 4 MB CSV fetched to be
        rejected by the scaler is a round trip for nothing."""
        from app.repositories import agent as agent_repo

        read: list[str] = []
        self._host(
            monkeypatch,
            [{"path": "runs.csv", "name": "runs.csv", "is_dir": False, "size": 120}],
            {},
            read,
        )
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="xc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert listing.files[0].thumbnail is None
        assert read == []

    async def test_an_image_too_large_to_draw_is_not_read_either(
        self, monkeypatch, mock_db_session
    ):
        """Checked off the listing entry rather than after the fetch: a 20 MB
        photograph would be read in full to be thrown away by the ceiling."""
        from app.repositories import agent as agent_repo

        read: list[str] = []
        self._host(
            monkeypatch,
            [{"path": "huge.png", "name": "huge.png", "is_dir": False, "size": 40 * 1024 * 1024}],
            {},
            read,
        )
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="xc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert listing.files[0].thumbnail is None
        assert read == []

    async def test_the_budget_bounds_a_page_of_photographs(self, monkeypatch, mock_db_session):
        """Twenty-five workspaces of images would otherwise be two hundred reads to
        draw them 64 pixels wide."""
        from app.repositories import agent as agent_repo
        from app.services.sandbox_workspace import THUMBNAIL_BUDGET

        read: list[str] = []
        many = [
            {"path": f"shot-{n}.png", "name": f"shot-{n}.png", "is_dir": False, "size": 120}
            for n in range(THUMBNAIL_BUDGET + 5)
        ]
        self._host(monkeypatch, many, {}, read)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="xc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert len(read) == THUMBNAIL_BUDGET
        assert sum(1 for file in listing.files if file.thumbnail is not None) == (THUMBNAIL_BUDGET)

    async def test_the_budget_goes_to_the_first_workspaces_listed(
        self, monkeypatch, mock_db_session
    ):
        """Hosts are read side by side, so the one listed first may answer last. The
        budget is still shared out in listing order: which tiles are drawn must not
        change from one page load to the next with whichever host was quicker. The
        first host's listing waits until the second has answered, so it lands last."""
        from pydantic_ai_backends import remote as remote_module

        from app.repositories import agent as agent_repo
        from app.services.sandbox_workspace import THUMBNAIL_BUDGET

        png = self._png()
        first = THUMBNAIL_BUDGET - 4
        quick_listed = threading.Event()

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                if path != ".":
                    return []
                if session_id == "slow":
                    assert quick_listed.wait(timeout=5)
                else:
                    quick_listed.set()
                count = first if session_id == "slow" else 10
                return [
                    {"path": f"{session_id}-{n}.png", "is_dir": False, "size": 120}
                    for n in range(count)
                ]

            def read_bytes(self, session_id, file_path):
                return png

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        rows = [
            _row(backend="service", session_id="slow", connection_id=uuid4()),
            _row(backend="service", session_id="quick", connection_id=uuid4()),
        ]
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=rows))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        drawn = [str(file.info.get("path")) for file in listing.files if file.thumbnail]
        assert sum(path.startswith("slow-") for path in drawn) == first
        assert sum(path.startswith("quick-") for path in drawn) == 4

    async def test_host_calls_are_bounded_across_requests_on_their_own_threads(
        self, monkeypatch, mock_db_session
    ):
        """Every host call holds a thread until the host answers, and a request
        builds its own service - so a per-request limit lets a few people opening
        the page at once take every thread of the default executor, which sign-in
        hashes passwords on. Two page loads at once still make at most
        `_HOST_CALLS_AT_ONCE` calls together, and none of them on that executor."""
        import asyncio
        import time

        from pydantic_ai_backends import remote as remote_module

        from app.repositories import agent as agent_repo
        from app.services.sandbox_workspace import _HOST_CALLS_AT_ONCE, THUMBNAIL_BUDGET

        png = self._png()
        counter = threading.Lock()
        in_flight = 0
        most = 0
        threads: set[str] = set()

        def _enter() -> None:
            nonlocal in_flight, most
            with counter:
                in_flight += 1
                most = max(most, in_flight)
                threads.add(threading.current_thread().name)

        def _leave() -> None:
            nonlocal in_flight
            with counter:
                in_flight -= 1

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                if path != ".":
                    return []
                _enter()
                time.sleep(0.02)
                _leave()
                return [
                    {"path": f"{session_id}-{n}.png", "is_dir": False, "size": 120}
                    for n in range(THUMBNAIL_BUDGET // 2)
                ]

            def read_bytes(self, session_id, file_path):
                _enter()
                time.sleep(0.02)
                _leave()
                return png

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        rows = [
            _row(backend="service", session_id=name, connection_id=uuid4())
            for name in ("one", "two", "three", "four")
        ]
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=rows))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listings = await asyncio.gather(
            SandboxWorkspaceService(mock_db_session).flat_files(_ctx()),
            SandboxWorkspaceService(mock_db_session).flat_files(_ctx()),
        )

        for listing in listings:
            assert sum(file.thumbnail is not None for file in listing.files) == (THUMBNAIL_BUDGET)
        assert 1 < most <= _HOST_CALLS_AT_ONCE
        assert threads and all(name.startswith("workspace-host") for name in threads)

    async def test_a_host_that_stops_answering_leaves_the_glyph(self, monkeypatch, mock_db_session):
        """Failure is silence, and the rest of the grid still draws. A thumbnail is
        decoration: refusing the listing over one unreadable image would take the
        page down to avoid a grey square."""
        from pydantic_ai_backends import remote as remote_module

        from app.repositories import agent as agent_repo

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                return (
                    [{"path": "gone.png", "name": "gone.png", "is_dir": False, "size": 120}]
                    if path == "."
                    else []
                )

            def read_bytes(self, session_id, file_path):
                raise RuntimeError("the host went away")

            def close(self):
                pass

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="xc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert [str(file.info.get("path")) for file in listing.files] == ["gone.png"]
        assert listing.files[0].thumbnail is None
        assert listing.unreadable == 0

    async def test_a_file_the_host_no_longer_holds_is_still_listed(
        self, monkeypatch, mock_db_session
    ):
        """A file deleted between the listing and the fetch answers with no bytes at
        all rather than raising."""
        from pydantic_ai_backends import remote as remote_module

        from app.repositories import agent as agent_repo

        class _Archive(_ClosesItsClient):
            def __init__(self, url, token="", timeout=None):
                pass

            def ls(self, session_id, path="."):
                return (
                    [{"path": "raced.png", "name": "raced.png", "is_dir": False, "size": 120}]
                    if path == "."
                    else []
                )

            def read_bytes(self, session_id, file_path):
                return None

            def close(self):
                pass

        monkeypatch.setattr(remote_module, "WorkspaceArchive", _Archive, raising=False)
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="xc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert listing.files[0].thumbnail is None

    async def test_a_png_that_is_not_a_png_draws_nothing(self, monkeypatch, mock_db_session):
        """The suffix is a claim, not a fact. What comes back is decoded by the
        scaler and a failure there is the same silence as an unreachable host."""
        from app.repositories import agent as agent_repo

        read: list[str] = []
        self._host(
            monkeypatch,
            [{"path": "liar.png", "name": "liar.png", "is_dir": False, "size": 120}],
            {"liar.png": b"this is not an image"},
            read,
        )
        _serve(monkeypatch, _resolved())
        row = _row(backend="service", session_id="xc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert read == ["liar.png"]
        assert listing.files[0].thumbnail is None


class TestWhatTheBrowserDoesNotShow:
    """Skills and spills are on disk and out of the listings.

    Both are the platform's own writing rather than an agent's work for a person,
    and both are needed where they are: a skill's resource is a script the shell
    runs and `collect_changes` diffs, and a spill is where a tool's overflowing
    output went. `/workspaces` was mostly `skills/<name>/SKILL.md` before this
    (#1064) - which was the right complaint about the wrong thing, so the files
    stayed and the browser stopped showing them.
    """

    async def test_a_conversations_files_are_the_conversations(self, monkeypatch, mock_db_session):
        stored = StateBackend()
        stored.write_bytes("/uploads/book.pdf", b"a")
        stored.write_bytes("/workspace/skills/code-review/SKILL.md", b"b")
        stored.write_bytes("/report.csv", b"c")
        row = _row(files=dict(stored.files))
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        found = await SandboxWorkspaceService(mock_db_session).listing(
            _ctx(), conversation_id=uuid4()
        )

        assert found is not None
        _, contents = found
        assert sorted(str(entry.get("path")) for entry in contents.entries) == [
            "/report.csv",
            "/uploads/book.pdf",
        ]

    async def test_a_container_spelling_a_skill_relatively_is_left_out_too(
        self, monkeypatch, mock_db_session
    ):
        """A container lists its workspace relative to its own root, so the file
        the `state` backend calls `/workspace/skills/...` arrives as `skills/...`.
        The browser has to drop both spellings, and a workspace written before the
        move holds the second one for real."""
        stored = StateBackend()
        stored.write_bytes("skills/code-review/SKILL.md", b"a")
        stored.write_bytes("/report.csv", b"b")
        row = _row(files=dict(stored.files))
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        found = await SandboxWorkspaceService(mock_db_session).listing(
            _ctx(), conversation_id=uuid4()
        )

        assert found is not None
        _, contents = found
        assert [str(entry.get("path")) for entry in contents.entries] == ["/report.csv"]

    @pytest.mark.parametrize("spelled", ["skills", "/workspace/skills", "tool_output", "skills/"])
    def test_the_folder_itself_is_left_out_not_only_what_is_in_it(self, spelled: str):
        """A container lists the directory beside its files; with the files gone
        it read as an empty `skills` folder the agent had made for nothing."""
        entries: list[FileInfo] = [
            {"name": "skills", "path": spelled, "is_dir": True},
            {"name": "skillset.md", "path": "/skillset.md", "is_dir": False},
            {"name": "w", "path": "/workspace/w", "is_dir": True},
        ]

        assert [entry["path"] for entry in browsable(entries)] == ["/skillset.md", "/workspace/w"]

    @pytest.mark.parametrize(
        "path",
        [
            ".venv/lib/python3.12/site-packages/py.py",
            "/workspace/app/__pycache__/main.cpython-312.pyc",
            "web/node_modules/react/index.js",
            ".pytest_cache",
            ".git/HEAD",
        ],
    )
    def test_what_a_toolchain_fills_is_left_out_at_any_depth(self, path: str):
        """A coding agent's virtualenv was a thousand files on Documents."""
        entries: list[FileInfo] = [
            {"name": path.rsplit("/", 1)[-1], "path": path, "is_dir": False},
            {"name": "main.py", "path": "/workspace/app/main.py", "is_dir": False},
        ]
        assert [entry["path"] for entry in browsable(entries)] == ["/workspace/app/main.py"]

    @pytest.mark.parametrize(
        "path", [".agenticos/coding-agent/a1.exit", "/workspace/.agenticos/coding-agent/x.session"]
    )
    def test_the_platforms_own_working_files_are_left_out(self, path: str):
        """A coding task's events and session are the platform's, not the agent's work."""
        entries: list[FileInfo] = [
            {"name": path.rsplit("/", 1)[-1], "path": path, "is_dir": False},
            {"name": "report.md", "path": "/workspace/report.md", "is_dir": False},
        ]
        assert [entry["path"] for entry in browsable(entries)] == ["/workspace/report.md"]

    async def test_the_flat_view_leaves_them_out_too(self, monkeypatch, mock_db_session):
        from app.repositories import agent as agent_repo

        stored = StateBackend()
        stored.write_bytes("/workspace/skills/code-review/checklist.md", b"a")
        stored.write_bytes("/summary.md", b"b")
        row = _row(files=dict(stored.files))
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)

        listing = await SandboxWorkspaceService(mock_db_session).flat_files(_ctx())

        assert [str(file.info.get("path")) for file in listing.files] == ["/summary.md"]

    async def test_they_are_not_counted_against_a_workspace_either(
        self, monkeypatch, mock_db_session
    ):
        """A count of four where a person can see one is a count nobody can check."""
        from app.repositories import agent as agent_repo

        stored = StateBackend()
        stored.write_bytes("/workspace/skills/code-review/SKILL.md", b"a")
        stored.write_bytes("/workspace/skills/code-review/checklist.md", b"b")
        stored.write_bytes("/summary.md", b"c")
        row = _row(files=dict(stored.files))
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)
        service = SandboxWorkspaceService(mock_db_session)

        overviews = await service.visible_to(_ctx())
        counted = await service.measured(_ctx(), overviews, hosts=False)

        assert counted.counts[row.id][0] == 1


class TestAListingCarriesWhatEachTileDraws:
    """The chat's Files panel and a workspace's own listing peek like All files does.

    Before, only the flat view carried a preview and a thumbnail, so the same CSV
    was its first lines on one screen and a grey glyph on the next.
    """

    @staticmethod
    def _stored() -> dict[str, object]:
        stored = StateBackend()
        stored.write_bytes("/uploads/sales.csv", b"region,value\nEU,41200\n")
        stored.write_bytes("/out/chart.png", _png())
        return dict(stored.files)

    async def test_a_conversation_listing_previews_text_and_draws_images(
        self, monkeypatch, mock_db_session
    ):
        row = _row(files=self._stored())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        found = await SandboxWorkspaceService(mock_db_session).listing(
            _ctx(), conversation_id=uuid4()
        )

        assert found is not None
        contents = found[1]
        assert contents.previews == {"/uploads/sales.csv": "region,value\nEU,41200\n"}
        assert set(contents.thumbnails) == {"/out/chart.png"}
        assert contents.thumbnails["/out/chart.png"].startswith("data:image/webp;base64,")

    async def test_a_workspace_listed_by_id_draws_no_tiles(self, monkeypatch, mock_db_session):
        """The explorer reading it draws a tree of names, so a tile here would be an
        image decoded for nobody (#1930)."""
        row = _row(files=self._stored())
        monkeypatch.setattr(workspace_repo, "get", AsyncMock(return_value=row))
        monkeypatch.setattr(workspace_repo, "list_for_reader", AsyncMock(return_value=[row]))

        _found, contents = await SandboxWorkspaceService(mock_db_session).files_of(_ctx(), row.id)

        assert {entry["path"] for entry in contents.entries} >= {
            "/uploads/sales.csv",
            "/out/chart.png",
        }
        assert contents.previews == {}
        assert contents.thumbnails == {}

    async def test_a_stored_workspace_draws_one_screen_of_images(
        self, monkeypatch, mock_db_session
    ):
        """A stored image costs no fetch, but its decode is the expensive half: forty
        large PNGs fit under the stored cap and used to be decoded on every listing."""
        from app.services.sandbox_workspace import THUMBNAIL_BUDGET

        stored = StateBackend()
        for n in range(THUMBNAIL_BUDGET + 6):
            stored.write_bytes(f"/out/shot-{n:02}.png", _png((8, 8)))
        row = _row(files=dict(stored.files))
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        found = await SandboxWorkspaceService(mock_db_session).listing(
            _ctx(), conversation_id=uuid4()
        )

        assert found is not None
        assert len(found[1].thumbnails) == THUMBNAIL_BUDGET

    async def test_a_stored_image_is_decoded_off_the_event_loop(self, monkeypatch, mock_db_session):
        """A grid of photographs decoded on the loop holds every other request."""
        import threading

        from app.services import sandbox_workspace as module

        decoded_on: list[str] = []
        real = module.stored_thumbnail

        def _recording(path: str, data: object) -> str | None:
            decoded_on.append(threading.current_thread().name)
            return real(path, data)

        monkeypatch.setattr(module, "stored_thumbnail", _recording)
        row = _row(files=self._stored())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))

        found = await SandboxWorkspaceService(mock_db_session).listing(
            _ctx(), conversation_id=uuid4()
        )

        assert found is not None
        assert set(found[1].thumbnails) == {"/out/chart.png"}
        assert decoded_on and all(name.startswith("file-io") for name in decoded_on)

    async def test_stored_and_host_images_share_one_screen_of_tiles(
        self, monkeypatch, mock_db_session
    ):
        """The flat view's allowance is request-wide: a stored workspace listed first
        spends it before a host is asked for anything."""
        from app.repositories import agent as agent_repo
        from app.services.sandbox_workspace import THUMBNAIL_BUDGET

        stored = StateBackend()
        for n in range(THUMBNAIL_BUDGET):
            stored.write_bytes(f"/out/shot-{n:02}.png", _png((8, 8)))
        state_row = _row(files=dict(stored.files))
        host_row = _row(backend="service", session_id="h-1", connection_id=uuid4())
        monkeypatch.setattr(
            workspace_repo, "list_for_reader", AsyncMock(return_value=[state_row, host_row])
        )
        monkeypatch.setattr(agent_repo, "get_many", AsyncMock(return_value={}))
        _no_conversations(monkeypatch)
        service = SandboxWorkspaceService(mock_db_session)
        host_entries = [{"path": "/remote.png", "size": 10, "is_dir": False}]

        async def _host_trees(ctx, rows):
            assert rows == [host_row]
            return [WorkspaceContents(entries=host_entries)]

        monkeypatch.setattr(service, "_host_trees", _host_trees)
        fetched = AsyncMock(return_value={})
        monkeypatch.setattr(service, "_host_thumbnails", fetched)

        listing = await service.flat_files(_ctx())

        assert sum(file.thumbnail is not None for file in listing.files) == THUMBNAIL_BUDGET
        assert fetched.await_args.args[2] == []

    async def test_a_host_backed_listing_draws_one_screen_of_images_and_previews_nothing(
        self, monkeypatch, mock_db_session
    ):
        row = _row(backend="service", session_id="dc-1", connection_id=uuid4())
        monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))
        service = SandboxWorkspaceService(mock_db_session)
        entries = [
            {"path": "/out/chart.png", "size": 10, "is_dir": False},
            {"path": "/out", "size": None, "is_dir": True},
        ]
        monkeypatch.setattr(
            service,
            "_entries",
            AsyncMock(return_value=WorkspaceContents(entries=entries)),
        )
        drawn = AsyncMock(return_value={"/out/chart.png": "data:image/webp;base64,AA"})
        monkeypatch.setattr(service, "_host_thumbnails", drawn)

        found = await service.listing(_ctx(), conversation_id=uuid4())

        assert found is not None
        assert found[1].previews == {}
        assert found[1].thumbnails == {"/out/chart.png": "data:image/webp;base64,AA"}
        # A directory is never fetched as an image.
        assert drawn.await_args.args[2] == ["/out/chart.png"]


@pytest.mark.parametrize("retry", [False, True], ids=["after_commit", "retry"])
@pytest.mark.parametrize(
    ("runtime", "default_runtime", "refused_runtime", "retry_purge_status", "expected_attaches"),
    [
        pytest.param("workbench", "workbench", None, None, ["workbench"], id="matching-default"),
        pytest.param(
            "desktop", "workbench", None, None, ["workbench", "desktop"], id="different-runtime"
        ),
        pytest.param(
            "retired", "workbench", None, None, ["workbench", "desktop"], id="no-matching-runtime"
        ),
        pytest.param("workbench", "workbench", "workbench", None, ["workbench"], id="default-busy"),
        pytest.param(
            "desktop", "workbench", "desktop", None, ["workbench", "desktop"], id="alternate-busy"
        ),
        pytest.param(
            "desktop",
            "retired",
            None,
            None,
            ["retired", "workbench", "desktop"],
            id="removed-default",
        ),
        pytest.param(
            "desktop",
            "workbench",
            None,
            204,
            ["workbench", "desktop", "workbench"],
            id="incomplete-erasure",
        ),
        pytest.param(
            "desktop",
            "workbench",
            None,
            410,
            ["workbench", "desktop", "workbench"],
            id="incomplete-erasure-already-gone",
        ),
        pytest.param(
            "desktop",
            "workbench",
            None,
            404,
            ["workbench", "desktop", "workbench", "workbench"],
            id="erased-concurrently",
        ),
    ],
)
async def test_retained_sandbox_files_are_purged(
    retry: bool,
    runtime: str,
    default_runtime: str,
    refused_runtime: str | None,
    retry_purge_status: int | None,
    expected_attaches: list[str],
    monkeypatch: pytest.MonkeyPatch,
    mock_db_session: AsyncMock,
    tombstones: _Tombstones,
) -> None:
    resolved = _resolved(default_runtime=default_runtime)
    _serve(monkeypatch, resolved)
    organization_id = uuid4()
    session_id = "retained-session"
    scope_key = "sc-retained"
    attached: list[str] = []
    deletes: list[str] = []
    purged = False
    fail_first_purge = retry_purge_status is not None
    should_purge = runtime in expected_attaches and refused_runtime is None and not fail_first_purge
    pending = PendingSandboxDestroy(
        id=uuid4(),
        organization_id=organization_id,
        connection_id=resolved.row.id,
        ref_id=session_id,
        scope_key=scope_key,
        attempts=1,
        next_attempt_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    session_path = f"/sessions/{session_id}"

    def host(request: httpx.Request) -> httpx.Response:
        nonlocal purged
        assert request.headers["X-Sandbox-Token"] == resolved.token
        if request.method == "POST" and request.url.path == "/sessions":
            body = json.loads(request.content)
            assert body["session_id"] == session_id
            assert body["attach"] is True
            assert body.get("reuse", False) is False
            assert body["tenant"] == str(organization_id)
            attached.append(body["runtime"])
            if body["runtime"] == "retired":
                return httpx.Response(
                    400, json={"detail": "Unknown runtime 'retired'. Allowed: desktop, workbench"}
                )
            if purged:
                return httpx.Response(404, json={"detail": "Session not found"})
            if deletes and not purged:
                return httpx.Response(
                    409, json={"detail": "Session erasure is incomplete; retry deletion with purge"}
                )
            if body["runtime"] == refused_runtime:
                return httpx.Response(409, json={"detail": "Session is opening"})
            if body["runtime"] != runtime:
                return httpx.Response(409, json={"detail": "Retained session scope does not match"})
            return httpx.Response(
                201,
                json={
                    "session": {
                        "session_id": session_id,
                        "runtime": runtime,
                        "tenant": str(organization_id),
                        "alive": True,
                        "created_at": 0,
                        "last_activity": 0,
                        "idle_seconds": 0,
                    },
                    "token": "session-token",
                },
            )
        if request.method == "GET" and request.url.path == "/policy":
            return httpx.Response(
                200,
                json={
                    "default_runtime": "workbench",
                    "runtimes": [
                        {"alias": "workbench", "image": "workbench-image"},
                        {"alias": "desktop", "image": "desktop-image"},
                    ],
                },
            )
        assert request.method == "DELETE"
        assert request.url.path == session_path
        assert request.url.params.get("purge") == "true"
        deletes.append(request.url.path)
        if fail_first_purge and len(deletes) == 1:
            return httpx.Response(
                503,
                json={"detail": "Retained session erasure could not be confirmed; retry cleanup"},
            )
        purged = True
        return httpx.Response(retry_purge_status or 204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(host)) as client:
        monkeypatch.setattr(sandbox_workspace, "_sandboxd_http", lambda: client)
        if retry:
            tombstones.due = [pending]
            destroyed = await retry_pending_destroys()
            assert destroyed == int(should_purge)
            assert tombstones.removed == ([pending.id] if should_purge else [])
            assert [pid for pid, _, _ in tombstones.postponed] == (
                [] if should_purge else [pending.id]
            )
        else:
            monkeypatch.setattr(
                sandbox_workspace.pending_destroy_repo, "add", AsyncMock(return_value=pending)
            )
            _conversation_holds(
                monkeypatch,
                _row(
                    organization_id=organization_id,
                    backend="service",
                    session_id=session_id,
                    connection_id=resolved.row.id,
                    scope_key=scope_key,
                ),
            )
            await SandboxWorkspaceService(mock_db_session).purge_for_conversation(
                _ctx(organization_id), conversation_id=uuid4()
            )
            assert attached == deletes == []
            await _committed(mock_db_session)
            assert tombstones.removed == ([pending.id] if should_purge else [])
        assert purged is should_purge
        assert deletes == ([session_path] if should_purge or fail_first_purge else [])
        if fail_first_purge:
            tombstones.due = [pending]
            assert await retry_pending_destroys() == 1
            assert purged
            assert deletes == [session_path, session_path]
            assert tombstones.removed == [pending.id]
    assert attached == expected_attaches


@pytest.mark.parametrize("retry", [False, True], ids=["after_commit", "retry"])
async def test_incomplete_erasure_404_after_sandboxd_restart_reattaches_and_purges(
    retry: bool,
    monkeypatch: pytest.MonkeyPatch,
    mock_db_session: AsyncMock,
    tombstones: _Tombstones,
) -> None:
    resolved = _resolved(default_runtime="workbench")
    _serve(monkeypatch, resolved)
    organization_id = uuid4()
    session_id = "retained-session"
    scope_key = "sc-retained"
    attached: list[str] = []
    deletes: list[str] = []
    erasure_fenced = True
    purged = False
    pending = PendingSandboxDestroy(
        id=uuid4(),
        organization_id=organization_id,
        connection_id=resolved.row.id,
        ref_id=session_id,
        scope_key=scope_key,
        attempts=1,
        next_attempt_at=datetime.now(UTC) - timedelta(minutes=1),
    )
    session_path = f"/sessions/{session_id}"

    def host(request: httpx.Request) -> httpx.Response:
        nonlocal erasure_fenced, purged
        assert request.headers["X-Sandbox-Token"] == resolved.token
        if request.method == "POST" and request.url.path == "/sessions":
            body = json.loads(request.content)
            assert body["tenant"] == str(organization_id)
            attached.append(body["runtime"])
            if erasure_fenced:
                return httpx.Response(
                    409, json={"detail": "Session erasure is incomplete; retry deletion with purge"}
                )
            if body["runtime"] != "desktop":
                return httpx.Response(409, json={"detail": "Retained session scope does not match"})
            return httpx.Response(
                201,
                json={
                    "session": {
                        "session_id": session_id,
                        "runtime": "desktop",
                        "tenant": str(organization_id),
                        "alive": True,
                        "created_at": 0,
                        "last_activity": 0,
                        "idle_seconds": 0,
                    },
                    "token": "session-token",
                },
            )
        if request.method == "GET" and request.url.path == "/policy":
            return httpx.Response(
                200,
                json={
                    "default_runtime": "workbench",
                    "runtimes": [
                        {"alias": "workbench", "image": "workbench-image"},
                        {"alias": "desktop", "image": "desktop-image"},
                    ],
                },
            )
        assert request.method == "DELETE"
        assert request.url.path == session_path
        assert request.url.params.get("purge") == "true"
        deletes.append(request.url.path)
        if len(deletes) == 1:
            # Simulate sandboxd restarting before fallback DELETE: in-memory fence is gone,
            # DELETE returns 404, but retained workspace files are still on disk.
            erasure_fenced = False
            return httpx.Response(404, json={"detail": "Session not found"})
        purged = True
        return httpx.Response(204)

    async with httpx.AsyncClient(transport=httpx.MockTransport(host)) as client:
        monkeypatch.setattr(sandbox_workspace, "_sandboxd_http", lambda: client)
        if retry:
            tombstones.due = [pending]
            assert await retry_pending_destroys() == 1
        else:
            monkeypatch.setattr(
                sandbox_workspace.pending_destroy_repo, "add", AsyncMock(return_value=pending)
            )
            _conversation_holds(
                monkeypatch,
                _row(
                    organization_id=organization_id,
                    backend="service",
                    session_id=session_id,
                    connection_id=resolved.row.id,
                    scope_key=scope_key,
                ),
            )
            await SandboxWorkspaceService(mock_db_session).purge_for_conversation(
                _ctx(organization_id), conversation_id=uuid4()
            )
            await _committed(mock_db_session)
    assert purged is True
    assert tombstones.removed == [pending.id]
    assert tombstones.postponed == []
    assert attached == ["workbench", "workbench", "desktop"]
    assert deletes == [session_path, session_path]


class TestADestroyThatFailsIsRetried:
    """#2209: the rows naming a remote sandbox go with the conversation or the
    project, so a destroy that failed after the commit left nothing that knew the
    sandbox existed - and a Daytona sandbox has no TTL behind it."""

    async def test_the_deletion_writes_a_tombstone_naming_the_sandbox(
        self, monkeypatch, mock_db_session, sandboxes, tombstones
    ):
        _serve(monkeypatch, _resolved())
        connection_id = uuid4()
        row = _row(backend="service", session_id="dc-1", connection_id=connection_id)
        _conversation_holds(monkeypatch, row)

        await SandboxWorkspaceService(mock_db_session).purge_for_conversation(
            _ctx(), conversation_id=uuid4()
        )

        assert tombstones.added == [
            {
                "organization_id": row.organization_id,
                "connection_id": connection_id,
                "ref_id": "dc-1",
                "scope_key": row.scope_key,
            }
        ]

    async def test_a_destroy_that_succeeds_removes_its_tombstone(
        self, monkeypatch, mock_db_session, sandboxes, tombstones
    ):
        _serve(monkeypatch, _resolved())
        _conversation_holds(
            monkeypatch, _row(backend="service", session_id="dc-1", connection_id=uuid4())
        )

        await SandboxWorkspaceService(mock_db_session).purge_for_conversation(
            _ctx(), conversation_id=uuid4()
        )
        await _committed(mock_db_session)

        assert len(sandboxes.destroyed) == 1
        assert len(tombstones.removed) == 1

    async def test_a_destroy_that_fails_leaves_its_tombstone(
        self, monkeypatch, mock_db_session, sandboxes, tombstones
    ):
        sandboxes.unreachable = RuntimeError("connection refused")
        _serve(monkeypatch, _resolved(kind="daytona", base_url=None))
        _conversation_holds(
            monkeypatch, _row(backend="service", session_id="dt-1", connection_id=uuid4())
        )

        await SandboxWorkspaceService(mock_db_session).purge_for_conversation(
            _ctx(), conversation_id=uuid4()
        )
        await _committed(mock_db_session)

        assert len(tombstones.added) == 1
        assert tombstones.removed == []

    async def test_a_connection_that_cannot_be_resolved_still_leaves_a_tombstone(
        self, monkeypatch, mock_db_session, sandboxes, tombstones
    ):
        """Resolving reads the vault; a key rotated away must not lose the sandbox."""
        _serve(monkeypatch, RuntimeError("vault refused"))
        _conversation_holds(
            monkeypatch, _row(backend="service", session_id="dc-1", connection_id=uuid4())
        )

        await SandboxWorkspaceService(mock_db_session).purge_for_conversation(
            _ctx(), conversation_id=uuid4()
        )
        await _committed(mock_db_session)

        assert len(tombstones.added) == 1
        assert sandboxes.destroyed == []

    async def test_the_sweep_destroys_what_is_due_and_forgets_it(
        self, monkeypatch, sandboxes, tombstones
    ):
        resolved = _resolved()
        _serve(monkeypatch, resolved)
        pending = MagicMock(
            id=uuid4(),
            organization_id=uuid4(),
            connection_id=resolved.row.id,
            ref_id="dc-1",
            scope_key="sc-1",
            attempts=2,
        )
        tombstones.due = [pending]

        assert await retry_pending_destroys() == 1

        assert sandboxes.destroyed == [
            WorkspaceRef(provider=f"sandboxd:{resolved.row.id}", id="dc-1")
        ]
        assert tombstones.removed == [pending.id]
        assert tombstones.postponed == []

    async def test_a_sweep_that_fails_postpones_and_moves_on(
        self, monkeypatch, sandboxes, tombstones, caplog
    ):
        """One provider that is down must not hold back the next sandbox."""
        sandboxes.unreachable = RuntimeError("connection refused")
        _serve(monkeypatch, _resolved(kind="daytona", base_url=None))
        first = MagicMock(
            id=uuid4(),
            organization_id=uuid4(),
            connection_id=uuid4(),
            ref_id="dt-1",
            scope_key="sc-1",
            attempts=0,
        )
        second = MagicMock(
            id=uuid4(),
            organization_id=uuid4(),
            connection_id=uuid4(),
            ref_id="dt-2",
            scope_key="sc-2",
            attempts=3,
        )
        tombstones.due = [first, second]

        with caplog.at_level(logging.WARNING):
            assert await retry_pending_destroys() == 0

        assert [(pid, attempts) for pid, attempts, _ in tombstones.postponed] == [
            (first.id, 1),
            (second.id, 4),
        ]
        assert tombstones.removed == []
        assert [r for r in caplog.records if r.message == "workspace_purge_retry_failed"]

    def test_the_pause_doubles_up_to_six_hours(self):
        now = datetime(2026, 10, 19, tzinfo=UTC)

        assert next_destroy_attempt(1, now) - now == timedelta(minutes=2)
        assert next_destroy_attempt(3, now) - now == timedelta(minutes=8)
        assert next_destroy_attempt(20, now) - now == RETRY_CAP

    def test_a_row_failing_for_weeks_is_still_postponed(self):
        """#2250: from about 41 attempts the uncapped power overflowed `timedelta`."""
        now = datetime(2026, 10, 19, tzinfo=UTC)

        assert next_destroy_attempt(41, now) - now == RETRY_CAP
        assert next_destroy_attempt(10_000, now) - now == RETRY_CAP


class TestTheWaitSink:
    """#2222: the sandbox client is handed the surface's sink as it is built."""

    async def test_a_sandboxd_workspace_is_handed_the_runs_sink(
        self, monkeypatch, mock_db_session, sandboxes
    ):
        _serve(monkeypatch, _resolved())
        _a_row_is_created(monkeypatch)
        heard = AsyncMock()

        await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service"), ctx=_ctx(), identity=_identity(), on_wait=heard
        )
        await sandboxes.made[0]["on_wait"]()

        heard.assert_awaited_once_with(True)

    async def test_the_end_of_the_open_is_said_once_and_only_after_a_wait(self):
        heard = AsyncMock()
        notice = sandbox_workspace._OpeningNotice(heard)

        await notice.settled()
        assert heard.await_count == 0
        await notice.waiting()
        await notice.settled()
        await notice.settled()

        assert [call.args for call in heard.await_args_list] == [(True,), (False,)]

    async def test_with_no_surface_there_is_no_sink(self, monkeypatch, mock_db_session, sandboxes):
        _serve(monkeypatch, _resolved())
        _a_row_is_created(monkeypatch)

        await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service"), ctx=_ctx(), identity=_identity()
        )

        assert sandboxes.made[0]["on_wait"] is None


async def test_the_real_client_is_handed_the_notice_and_the_shared_client():
    """Against the installed library, not the fake: `on_wait` arrived in
    pydantic-ai-backend 0.2.34, and an older one would refuse the keyword."""
    from pydantic_ai_backends.workspaces import SandboxdWorkspace as RealSandboxd

    notice = AsyncMock()
    made = SandboxWorkspaceService._service_capability(_resolved(), "sc-1", on_wait=notice)
    again = SandboxWorkspaceService._service_capability(_resolved(), "sc-2")

    assert isinstance(made, RealSandboxd)
    assert made.on_wait is notice
    # One pool for every workspace in the process, not a connection per request.
    assert made.client is not None
    assert made.client is again.client
    await sandbox_workspace.close_sandboxd_client()


class TestTheSharedSandboxdClient:
    def test_another_loop_gets_its_own_client(self):
        """Connections belong to the loop that opened them."""
        import asyncio

        async def take() -> object:
            return sandbox_workspace._sandboxd_http()

        first = asyncio.run(take())
        second = asyncio.run(take())

        assert first is not second
        asyncio.run(sandbox_workspace.close_sandboxd_client())

    def test_closing_from_another_loop_drops_it_rather_than_raising(self, monkeypatch):
        import asyncio

        async def warm() -> None:
            client = sandbox_workspace._sandboxd_http()
            # What `aclose` says for connections whose loop has gone.
            monkeypatch.setattr(
                client, "aclose", AsyncMock(side_effect=RuntimeError("Event loop is closed"))
            )

        asyncio.run(warm())
        asyncio.run(sandbox_workspace.close_sandboxd_client())

        assert sandbox_workspace._sandboxd_client is None

    async def test_a_closed_client_is_rebuilt(self):
        first = sandbox_workspace._sandboxd_http()
        await first.aclose()

        assert sandbox_workspace._sandboxd_http() is not first
        await sandbox_workspace.close_sandboxd_client()
        # Closing twice is a shutdown that found nothing to close.
        await sandbox_workspace.close_sandboxd_client()


class TestLocalDeviceSelection:
    async def test_a_local_target_is_not_silently_ignored_without_a_sandbox(self, mock_db_session):
        from app.schemas.local_target import LocalTarget

        with pytest.raises(BadRequestError, match="Sandbox capability"):
            await SandboxWorkspaceService(mock_db_session).open(
                AgentSpec(name="Plain"),
                ctx=_ctx(),
                identity=_identity(),
                local=LocalTarget(folder="/approved"),
            )

    @pytest.mark.parametrize("mode", ["read_only", "workspace_write", "full_access"])
    async def test_only_the_callers_device_is_resolved(self, mode, monkeypatch, mock_db_session):
        from app.schemas.local_target import LocalTarget
        from app.services import device_hub

        ctx = _ctx()
        session = uuid4()
        wait = AsyncMock(
            return_value=device_hub.Device(
                session_id=session, user_id=ctx.user_id, platform="macos"
            )
        )
        monkeypatch.setattr(device_hub, "wait_for", wait)
        service = SandboxWorkspaceService(mock_db_session)
        identity = _identity()
        result = await service.open(
            _spec(),
            ctx=ctx,
            identity=identity,
            local=LocalTarget(folder="/approved", mode=mode, device_id=session),
        )
        assert result is not None and result.local
        assert result.row_id is None
        assert result.workspace.backend.session_id == session
        # The run's agent rides along: the app may hold consent for that agent.
        assert result.workspace.backend._agent_id == identity.agent_id
        wait.assert_awaited_once_with(ctx.user_id, session, timeout=0)
        assert "/approved" in result.briefing
        await service.close(result)

    @pytest.mark.security
    @pytest.mark.parametrize("identity", ["anonymous", "key", "publisher"])
    async def test_nonpersonal_runs_never_contact_a_computer(
        self, identity, monkeypatch, mock_db_session
    ):
        from dataclasses import replace

        from app.schemas.local_target import LocalTarget
        from app.services import device_hub

        ctx = _ctx()
        ctx = (
            replace(ctx, user_id=None)
            if identity == "anonymous"
            else replace(ctx, api_key_id=uuid4())
            if identity == "key"
            else replace(ctx, subject_is_publisher_fallback=True)
        )
        wait = AsyncMock()
        monkeypatch.setattr(device_hub, "wait_for", wait)
        with pytest.raises(BadRequestError, match="Only your own"):
            await SandboxWorkspaceService(mock_db_session)._open_local(
                ctx, LocalTarget(folder="/approved")
            )
        wait.assert_not_called()

    @pytest.mark.parametrize("back", [True, False])
    @pytest.mark.parametrize("notify", [True, False])
    async def test_wait_state_is_cleared_on_reconnect_or_timeout(
        self, back, notify, monkeypatch, mock_db_session
    ):
        from app.schemas.local_target import LocalTarget
        from app.services import device_hub

        ctx = _ctx()
        device = device_hub.Device(session_id=uuid4(), user_id=ctx.user_id, platform="macos")
        wait = AsyncMock(side_effect=[None, device if back else None])
        monkeypatch.setattr(device_hub, "wait_for", wait)
        sink = AsyncMock() if notify else None
        service = SandboxWorkspaceService(mock_db_session)
        if back:
            result = await service._open_local(ctx, LocalTarget(folder="/approved"), on_wait=sink)
            assert result.local
        else:
            with pytest.raises(BadRequestError, match="not connected"):
                await service._open_local(ctx, LocalTarget(folder="/approved"), on_wait=sink)
        if sink is not None:
            assert [call.args for call in sink.await_args_list] == [(True,), (False,)]


@pytest.mark.parametrize("runtime", [None, "chosen-template"])
def test_an_e2b_sandbox_connection_supplies_its_own_key_and_template(runtime: str | None) -> None:
    with patch("app.services.sandbox_workspace.E2BWorkspace") as factory:
        result = SandboxWorkspaceService._service_capability(
            _resolved(kind="e2b", default_runtime="desktop", token="tenant-key"),
            "scope",
            runtime=runtime,
        )
    assert result is factory.return_value
    factory.assert_called_once_with(api_key="tenant-key", template=runtime or "desktop")


@pytest.mark.anyio
@pytest.mark.parametrize("computer", [False, True])
async def test_browser_only_selection_keeps_the_agents_sandbox(
    mock_db_session, monkeypatch, computer: bool
):
    from app.schemas.local_target import LocalTarget

    service = SandboxWorkspaceService(mock_db_session)
    local = AsyncMock()
    cloud = AsyncMock(return_value=None)
    monkeypatch.setattr(service, "_open_local", local)
    monkeypatch.setattr(service, "_open_config", cloud)
    target = LocalTarget(browser=not computer, computer=computer)
    result = await service.open(
        AgentSpec(name="Browser"), ctx=_ctx(), identity=_identity(), local=target
    )
    assert result is None
    local.assert_not_awaited()
    cloud.assert_not_awaited()
    await service.open(_spec(), ctx=_ctx(), identity=_identity(), local=target)
    cloud.assert_awaited_once()
    local.assert_not_awaited()


@pytest.mark.anyio
async def test_discard_cannot_target_an_unadmitted_or_foreign_personal_workspace() -> None:
    from unittest.mock import AsyncMock

    from app.core.exceptions import AuthorizationError
    from app.db.models.agent_workspace import AgentWorkspace
    from app.services.sandbox_workspace import SandboxWorkspaceService

    org = uuid4()
    ctx = AuthContext(user_id=uuid4(), organization_id=org, role="owner")
    for row in (
        AgentWorkspace(organization_id=org, coding_account_id=None),
        AgentWorkspace(organization_id=uuid4(), coding_account_id=uuid4()),
    ):
        db = AsyncMock()
        with pytest.raises(AuthorizationError):
            await SandboxWorkspaceService(db).discard_personal_coding(ctx, row)
        db.execute.assert_not_awaited()


def test_private_namespaces_are_isolated_and_cannot_widen_workspace_scope() -> None:
    from dataclasses import replace

    identity = WorkspaceIdentity(
        organization_id=uuid4(),
        agent_id=uuid4(),
        run_id=uuid4(),
        conversation_id=uuid4(),
        user_id=str(uuid4()),
        namespace=uuid4(),
    )
    first = scope_key(identity, "user", "service")
    assert first == scope_key(replace(identity, run_id=uuid4()), "user", "service")
    assert first != scope_key(replace(identity, namespace=uuid4()), "user", "service")
    assert first != scope_key(replace(identity, user_id=str(uuid4())), "user", "service")
    with pytest.raises(WorkspaceScopeUnavailable):
        scope_key(identity, "conversation", "service")


@pytest.mark.anyio
async def test_personal_coding_teardown_selection_requires_an_owner_boundary() -> None:
    from app.repositories import agent_workspace

    db = AsyncMock()
    with pytest.raises(ValueError, match="requires an owner"):
        await agent_workspace.list_personal_coding(db)
    db.execute.assert_not_awaited()


@pytest.mark.parametrize(
    "session,detail,status,code",
    [
        (None, "No workspace for session: sc-deadbeef-cafe", 404, "workspace_not_retained"),
        ("sc-deadbeef-cafe", "No workspace for session: sc-deadbeef-cafe", 404, None),
        (None, "Not Found", 404, None),
        (None, "No workspace for session: another-session", 404, None),
        (None, "No workspace for session: sc-deadbeef-cafe", 401, None),
        (None, "This service keeps no workspaces on disk", 409, None),
        (None, "Could not reach the sandbox service", None, None),
    ],
)
async def test_missing_archive_is_not_confused_with_empty_files_or_a_connection_fault(
    monkeypatch, mock_db_session, session, detail, status, code
):
    from pydantic_ai_backends import remote as remote_module

    class Archive(_ClosesItsClient):
        def __init__(self, url, token="", timeout=None):
            pass

        def ls(self, session_id, path="."):
            raise WorkspaceArchiveError(json.dumps({"detail": detail}), status)

        def trees(self, session_ids, path=".", *, max_depth, max_entries):
            return {
                session_id: WorkspaceArchiveError(json.dumps({"detail": detail}), status)
                for session_id in session_ids
            }

    monkeypatch.setattr(remote_module, "WorkspaceArchive", Archive)
    _serve(monkeypatch, _resolved())
    row = _row(backend="service", session_id=session, connection_id=uuid4())
    monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))
    service = SandboxWorkspaceService(mock_db_session)
    found = await service.listing(_ctx(), conversation_id=uuid4())
    assert found is not None
    assert found[1].entries == []
    assert found[1].unreadable_code == code
    assert detail in found[1].unreadable_reason
    batched = await service._host_trees(_ctx(), [row])
    assert batched[0].unreadable_code == code
    assert detail in batched[0].unreadable_reason


async def test_legacy_archive_without_a_recorded_session_still_lists_real_files(
    monkeypatch, mock_db_session
):
    from pydantic_ai_backends import remote as remote_module

    class Archive(_ClosesItsClient):
        def __init__(self, url, token="", timeout=None):
            pass

        def ls(self, session_id, path="."):
            return [{"path": "notes.txt", "size": 4, "is_dir": False}]

    monkeypatch.setattr(remote_module, "WorkspaceArchive", Archive)
    _serve(monkeypatch, _resolved())
    row = _row(backend="service", session_id=None, connection_id=uuid4())
    monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))
    found = await SandboxWorkspaceService(mock_db_session).listing(_ctx(), conversation_id=uuid4())
    assert found is not None
    assert found[1].entries[0]["path"] == "notes.txt"
    assert found[1].unreadable_reason is None and found[1].unreadable_code is None


async def test_creating_a_file_materializes_the_session_and_makes_the_archive_browsable(
    monkeypatch, mock_db_session, sandboxes
):
    mock_db_session.add = MagicMock()
    from pydantic_ai_backends import remote as remote_module

    row = _row(backend="service", session_id=None, connection_id=uuid4())
    for method in ("get_by_key", "touch"):
        monkeypatch.setattr(workspace_repo, method, AsyncMock(return_value=row))
    monkeypatch.setattr(workspace_repo, "list_for_conversation", AsyncMock(return_value=[row]))
    mock_db_session.get = AsyncMock(return_value=row)

    async def record_session(db, *, workspace, session_id):
        workspace.session_id = session_id
        return workspace

    monkeypatch.setattr(workspace_repo, "record_session", record_session)
    _serve(monkeypatch, _resolved())

    class Archive(_ClosesItsClient):
        def __init__(self, url, token="", timeout=None):
            pass

        def ls(self, session_id, path="."):
            if not (sandboxes.root / "notes.txt").exists():
                raise WorkspaceArchiveError(
                    json.dumps({"detail": f"No workspace for session: {session_id}"}), 404
                )
            return [{"path": "notes.txt", "size": 4, "is_dir": False}]

    monkeypatch.setattr(remote_module, "WorkspaceArchive", Archive)
    service = SandboxWorkspaceService(mock_db_session)
    before = await service.listing(_ctx(), conversation_id=uuid4())
    assert before is not None and before[1].unreadable_code == "workspace_not_retained"
    opened = await service.open(_spec(backend="service"), ctx=_ctx(), identity=_identity())
    assert opened is not None
    await opened.workspace.write_bytes("notes.txt", b"kept")
    closed = await service.close(opened)
    assert closed is None
    assert row.session_id is not None
    after = await service.listing(_ctx(), conversation_id=uuid4())
    assert after is not None
    assert after[1].unreadable_reason is None and after[1].unreadable_code is None
    assert after[1].entries[0]["path"] == "notes.txt"


@pytest.mark.parametrize("scope", ["run", "conversation"])
async def test_private_docker_workspace_receives_only_its_immutable_mount_credential(
    monkeypatch: pytest.MonkeyPatch,
    mock_db_session: AsyncMock,
    sandboxes: _Sandboxes,
    scope: str,
) -> None:
    from pydantic import SecretStr

    from app.schemas.project_filesystem_authority import ProjectFilesystemCredential
    from app.services.project_filesystem_bindings import ProjectFilesystemBindingService

    resolved = _resolved()
    _serve(monkeypatch, resolved)
    _a_row_is_created(monkeypatch)
    monkeypatch.setattr(
        SandboxConnectionService, "supports_project_filesystem", AsyncMock(return_value=True)
    )
    credential = ProjectFilesystemCredential(uuid4(), SecretStr("private-binding-token"))
    mint = AsyncMock(return_value=credential)
    monkeypatch.setattr(ProjectFilesystemBindingService, "credential", mint)
    identity = _identity()
    opened = await SandboxWorkspaceService(mock_db_session).open(
        _spec(backend="service"), ctx=_ctx(), identity=identity, scope_override=scope
    )
    assert opened is not None
    assert opened.filesystem_binding_id == credential.binding_id
    [adapter] = sandboxes.made
    assert adapter["filesystem_binding"].id == credential.binding_id
    assert adapter["filesystem_binding"].token == credential.token
    assert "private-binding-token" not in repr(opened)
    mint.assert_awaited_once_with(
        organization_id=identity.organization_id,
        connection_id=resolved.row.id,
        session_name=opened.scope_key,
        workspace_id=opened.row_id,
        conversation_id=identity.conversation_id,
    )


@pytest.mark.security
@pytest.mark.parametrize("already_bound", [False, True])
async def test_enabling_mounts_preserves_retained_ordinary_sessions_and_their_files(
    monkeypatch: pytest.MonkeyPatch,
    mock_db_session: AsyncMock,
    sandboxes: _Sandboxes,
    already_bound: bool,
) -> None:
    from pydantic import SecretStr

    from app.db.models.project_filesystem import ProjectFilesystemBinding
    from app.schemas.project_filesystem_authority import ProjectFilesystemCredential
    from app.services.project_filesystem_bindings import ProjectFilesystemBindingService

    resolved = _resolved()
    _serve(monkeypatch, resolved)
    row = _row(backend="service", session_id="retained-session", connection_id=resolved.row.id)
    monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=row))
    monkeypatch.setattr(workspace_repo, "touch", AsyncMock(return_value=row))
    monkeypatch.setattr(
        SandboxConnectionService, "supports_project_filesystem", AsyncMock(return_value=True)
    )
    credential = ProjectFilesystemCredential(uuid4(), SecretStr("retained-binding-token"))
    lookup = AsyncMock(
        return_value=ProjectFilesystemBinding(id=credential.binding_id) if already_bound else None
    )
    monkeypatch.setattr(sandbox_workspace.filesystem_binding_repo, "binding_for_session", lookup)
    mint = AsyncMock(return_value=credential)
    monkeypatch.setattr(ProjectFilesystemBindingService, "credential", mint)
    (sandboxes.root / "retained.txt").write_text("existing private files")
    mock_db_session.add = MagicMock()
    identity = _identity()
    opened = await SandboxWorkspaceService(mock_db_session).open(
        _spec(backend="service"), ctx=_ctx(), identity=identity
    )
    assert opened is not None
    assert await opened.workspace.read_text("retained.txt") == "existing private files"
    assert sandboxes.attached == [
        WorkspaceRef(provider=f"sandboxd:{resolved.row.id}", id="retained-session")
    ]
    assert sandboxes.destroyed == []
    lookup.assert_awaited_once_with(
        mock_db_session,
        organization_id=identity.organization_id,
        connection_id=resolved.row.id,
        session_name=opened.scope_key,
    )
    [adapter] = sandboxes.made
    if already_bound:
        assert opened.filesystem_binding_id == credential.binding_id
        assert adapter["filesystem_binding"].id == credential.binding_id
        assert adapter["filesystem_binding"].token == credential.token
        mint.assert_awaited_once()
    else:
        assert opened.filesystem_binding_id is None and adapter["filesystem_binding"] is None
        mint.assert_not_awaited()


@pytest.mark.security
async def test_invalid_retained_mount_binding_is_not_downgraded_to_an_ordinary_workspace(
    monkeypatch: pytest.MonkeyPatch,
    mock_db_session: AsyncMock,
    sandboxes: _Sandboxes,
) -> None:
    from app.core.exceptions import AuthorizationError
    from app.db.models.project_filesystem import ProjectFilesystemBinding
    from app.services.project_filesystem_bindings import ProjectFilesystemBindingService

    resolved = _resolved()
    _serve(monkeypatch, resolved)
    row = _row(
        backend="service", session_id="retained-bound-session", connection_id=resolved.row.id
    )
    monkeypatch.setattr(workspace_repo, "get_by_key", AsyncMock(return_value=row))
    monkeypatch.setattr(workspace_repo, "touch", AsyncMock(return_value=row))
    monkeypatch.setattr(
        SandboxConnectionService, "supports_project_filesystem", AsyncMock(return_value=True)
    )
    monkeypatch.setattr(
        sandbox_workspace.filesystem_binding_repo,
        "binding_for_session",
        AsyncMock(return_value=ProjectFilesystemBinding(id=uuid4())),
    )
    monkeypatch.setattr(
        ProjectFilesystemBindingService,
        "credential",
        AsyncMock(
            side_effect=AuthorizationError(message="The sandbox filesystem identity changed")
        ),
    )
    (sandboxes.root / "retained.txt").write_text("existing private files")
    with pytest.raises(AuthorizationError, match="identity changed"):
        await SandboxWorkspaceService(mock_db_session).open(
            _spec(backend="service"), ctx=_ctx(), identity=_identity()
        )
    assert sandboxes.made == sandboxes.attached == sandboxes.destroyed == []
    assert (sandboxes.root / "retained.txt").read_text() == "existing private files"
