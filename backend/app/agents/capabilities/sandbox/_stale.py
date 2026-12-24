"""Tell the model which shared project files changed since it read them.

The run's project workspace records each project file the run read or wrote
(`StaleFilesPort`). Before each model request this capability asks it which of
them now differ, and sends Pydantic AI Harness's own request-scoped notice,
`StaleFilesPart`, so a history reads the same as under `ReportStaleFiles`.

The runner adds it once per run that has a project workspace, whichever tools
reach the project. A delegate that shares the workspace gets its own, which asks
the pinned copy of the workspace the delegate runs in.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable
from uuid import UUID

from pydantic_ai import Authority, RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ModelRequest, OperatorText, WorkspaceSource
from pydantic_ai.models import ModelRequestContext
from pydantic_ai_harness.report_stale_files import StaleFilesPart
from pydantic_ai_harness.report_stale_files._capability import _render

from app.agents.deps import AgentDeps

STALE_TRACKED_FILES = 20
"""How many project files a run keeps checking, most recently read or written first."""

STALE_CHECKED_BYTES = 1 << 20
"""How many bytes of a sandbox project's files one check reads; a file that does not fit waits.

A stored project's check compares stored digests and reads no file."""

STALE_REPORTED_FILES = 20
"""How many paths one notice names; the rest are counted."""

STALE_CHECK_SECONDS = 2.0
"""How long one check may hold the project, its locks included; one that runs out reports nothing."""

_RANK: dict[Authority, int] = {"none": 0, "user": 1, "operator": 2}


@dataclass(frozen=True)
class StaleSharedFiles:
    """The tracked files of the current project that changed or were deleted.

    Attributes:
        changed: Paths whose content differs from what the run last read or wrote.
        deleted: Paths no longer in the project, or replaced by a directory.
        sources: Where each named path is, with the authority of that file.
        project_id: The selected project the paths are in.
        project_tools: Whether the run reads that project with the project file
            tools, because its own workspace answers the generic file tools.
    """

    changed: tuple[str, ...]
    deleted: tuple[str, ...]
    sources: tuple[WorkspaceSource, ...]
    project_id: UUID
    project_tools: bool


@runtime_checkable
class StaleFilesPort(Protocol):
    """A run's project workspace that can say which files it read have changed."""

    async def stale_shared_files(self) -> StaleSharedFiles | None:
        """The changed and deleted tracked files, or `None` when nothing is tracked or changed."""


def least_trusted(sources: Sequence[WorkspaceSource]) -> WorkspaceSource:
    """The source with the lowest authority, so a notice is never louder than its least trusted path."""
    return min(sources, key=lambda source: _RANK[source.authority])


def where(stale: StaleSharedFiles) -> str:
    """Which workspace the notice's paths are in, and the tools that read them."""
    tools = (
        "Use the project's `read_current_project_file` tool if available. "
        "The other file tools use your own workspace."
        if stale.project_tools
        else "The file tools read them there."
    )
    return f"These paths are in the selected shared project {stale.project_id}. {tools}"


@dataclass
class StaleProjectFiles(AbstractCapability[AgentDeps]):
    """Name the shared project files that changed since the run read or wrote them.

    Attributes:
        port: The run's project workspace. A delegate's capability has none and
            asks the workspace its run was given, its pinned copy of the parent's.
    """

    port: StaleFilesPort | None = None

    def _port(self, ctx: RunContext[AgentDeps]) -> StaleFilesPort | None:
        for candidate in (ctx.workspace, ctx.workspace.backend):
            if isinstance(candidate, StaleFilesPort):
                return candidate
        return self.port

    async def before_model_request(
        self, ctx: RunContext[AgentDeps], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        """Enqueue a request-scoped notice when a tracked project file changed."""
        messages = request_context.messages
        if not messages or not isinstance(messages[-1], ModelRequest):
            return request_context
        port = self._port(ctx)
        stale = None if port is None else await port.stale_shared_files()
        if stale is not None:
            ctx.enqueue(
                StaleFilesPart(
                    content=OperatorText(
                        f"{where(stale)}\n\n"
                        + _render(stale.changed, stale.deleted, STALE_REPORTED_FILES)
                    ),
                    source=least_trusted(stale.sources),
                    scope="request",
                    changed=stale.changed,
                    deleted=stale.deleted,
                )
            )
        return request_context
