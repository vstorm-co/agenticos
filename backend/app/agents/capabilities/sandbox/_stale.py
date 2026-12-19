"""Tell the model which shared project files changed since it read them.

The run's project workspace records each project file the run read or wrote
(`StaleFilesPort`). Before each model request this capability asks it which of
them now differ, and sends Pydantic AI Harness's own request-scoped notice,
`StaleFilesPart`, so a history reads the same as under `ReportStaleFiles`.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol, runtime_checkable

from pydantic_ai import Authority, RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ModelRequest, OperatorText, WorkspaceSource
from pydantic_ai.models import ModelRequestContext
from pydantic_ai_harness.report_stale_files import StaleFilesPart
from pydantic_ai_harness.report_stale_files._capability import _render

from app.agents.deps import AgentDeps
from app.core.config import settings

STALE_TRACKED_FILES = 20
"""How many project files a run keeps checking, most recently read or written first."""

STALE_CHECKED_BYTES = 1 << 20
"""How many bytes of those files one check reads; a file that does not fit waits for the next."""

STALE_REPORTED_FILES = 20
"""How many paths one notice names; the rest are counted."""

_RANK: dict[Authority, int] = {"none": 0, "user": 1, "operator": 2}


@dataclass(frozen=True)
class StaleSharedFiles:
    """The tracked files of the current project that changed or were deleted.

    Attributes:
        changed: Paths whose content differs from what the run last read or wrote.
        deleted: Paths no longer in the project, or replaced by a directory.
        sources: Where each named path is, with the authority of that file.
    """

    changed: tuple[str, ...]
    deleted: tuple[str, ...]
    sources: tuple[WorkspaceSource, ...]


@runtime_checkable
class StaleFilesPort(Protocol):
    """A run's project workspace that can say which files it read have changed."""

    async def stale_shared_files(self) -> StaleSharedFiles | None:
        """The changed and deleted tracked files, or `None` when nothing is tracked or changed."""


def least_trusted(sources: Sequence[WorkspaceSource]) -> WorkspaceSource:
    """The source with the lowest authority, so a notice is never louder than its least trusted path."""
    return min(sources, key=lambda source: _RANK[source.authority])


@dataclass
class StaleProjectFiles(AbstractCapability[AgentDeps]):
    """Name the shared project files that changed since the run read or wrote them."""

    port: StaleFilesPort | None = None

    async def before_model_request(
        self, ctx: RunContext[AgentDeps], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        """Enqueue a request-scoped notice when a tracked project file changed."""
        messages = request_context.messages
        if not messages or not isinstance(messages[-1], ModelRequest):
            return request_context
        # A specialist receives a pinned snapshot only when it runs. The
        # resource also covers private project tools with no Sandbox binding.
        workspace = ctx.workspace
        candidate = workspace if isinstance(workspace, StaleFilesPort) else workspace.backend
        port = candidate if isinstance(candidate, StaleFilesPort) else self.port
        if port is None:
            return request_context
        stale = await port.stale_shared_files()
        if stale is not None:
            ctx.enqueue(
                StaleFilesPart(
                    content=OperatorText(
                        "Shared files in the selected project. Use the project file tools.\n"
                        + _render(stale.changed, stale.deleted, STALE_REPORTED_FILES)
                    ),
                    source=least_trusted(stale.sources),
                    scope="request",
                    changed=stale.changed,
                    deleted=stale.deleted,
                )
            )
        return request_context


def stale_file_notices(resource: object) -> tuple[StaleProjectFiles, ...]:
    """The request hook is independent of permission to use shell tools."""
    if not settings.PROJECT_STALE_FILE_NOTICES:
        return ()
    return (StaleProjectFiles(resource if isinstance(resource, StaleFilesPort) else None),)
