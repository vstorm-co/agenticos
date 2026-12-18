"""The workspace capability, and the text the model reads about it.

The file and shell tools come from `pydantic-ai-backend`; project selection is
owned by `_project.py`. There is no copied filesystem `_toolset.py` here -
this is the `skills` arrangement, where the library owns the implementation and
this repository owns the presentation. What lives here instead is the tool
declaration, which is used twice and must be one list: registration in
`__init__.py` publishes it to the Builder, and the same descriptions are handed
to the library so the model reads exactly what the catalog shows.

That single source is the point. The person deciding which of these tools needs
approval and the model deciding when to call one should be looking at the same
sentence; two copies in two repositories drift, and nothing reports it.
"""

import ntpath
from dataclasses import dataclass
from typing import Any

from httpx import HTTPError
from pydantic_ai import ModelRetry, RunContext
from pydantic_ai.capabilities import CombinedCapability, Toolset
from pydantic_ai.toolsets import AbstractToolset, WrapperToolset
from pydantic_ai.toolsets.abstract import ToolsetTool
from pydantic_ai.workspaces import Workspace, WorkspaceError
from pydantic_ai_backends import ConsoleCapability, StateWorkspace
from pydantic_ai_backends.permissions import PermissionChecker
from pydantic_ai_backends.toolsets.descriptions import TOOL_TEXT

from app.agents.capabilities._registry import CapabilityToolInfo
from app.agents.capabilities.sandbox._permissions import workspace_ruleset
from app.agents.capabilities.sandbox._present import (
    PRESENT_FILE_TOOL,
    FilePresenterPort,
    present_tools,
)
from app.agents.capabilities.sandbox._preview import (
    OPEN_PREVIEW_TOOL,
    SandboxPreviewPort,
    preview_tools,
)
from app.agents.capabilities.sandbox._project import (
    EXECUTION_TOOL,
    PROJECT_TOOL,
    ProjectWorkspacePort,
    project_tools,
)

# What leaves the workspace as it was. A workspace can outlive the run, so a
# write to it is a write an eval must not make.
_READS = frozenset({"ls", "read_file", "glob", "grep"})

WORKSPACE_TOOLS: tuple[CapabilityToolInfo, ...] = (
    *(
        CapabilityToolInfo(
            id=tool_id,
            description=TOOL_TEXT[tool_id].summary,
            side_effecting=tool_id == "execute",
            read_only=tool_id in _READS,
        )
        for tool_id in ("ls", "read_file", "glob", "grep", "write_file", "edit_file", "execute")
    ),
    PROJECT_TOOL,
    EXECUTION_TOOL,
    PRESENT_FILE_TOOL,
    OPEN_PREVIEW_TOOL,
)
"""Every tool the workspace offers, declared once, with the library's own text.

All ten are declared even though a configuration may omit shell execution or
previews: a tool absent
from this list cannot be gated by the approval policy or renamed by a binding,
and the dangerous half of that is silent. `execute` in particular stays declared
for the `state` backend, which has no shell - the library answers such a call
with a readable error rather than an exception, and a declaration that comes and
goes with the configuration would mean an approval policy that does too.

The text is **imported, not written here**, and both halves come from one
object. `TOOL_TEXT[id].summary` is the sentence the Builder shows a person; the
model gets that same sentence plus the usage and the return shape, rendered by
the library. One source, so the two cannot drift, and neither is a paraphrase of
the other.

That is `pydantic-ai-backend` 0.2.28. Before it there was only the full
description, and the Builder rendered all two and a half thousand characters of
`execute` - git safety, package managers, what to do after three failed
attempts - beside a checkbox. The fix people reach for is to write a short label
here instead, which is how a tool's description, the strongest prompt in the
product, gets replaced by a caption for a form. The summary is that label, and
the prompt keeps everything else.

**Only `execute` is side-effecting.** Writing a file used to be too, and that was
wrong in a way only visible from using it: a workspace is scratch space deleted
with the conversation it belongs to, so `write_file` is not the same class of act
as sending an email - and an agent that must ask before every write cannot do
multi-step work at all. The author's move then is to turn the gate off entirely,
which loses the one that mattered. `execute` runs arbitrary commands on somebody's
host; it is what `sandbox:execute` exists for, and it is the one worth a person
looking. A binding that wants the stricter behaviour still gets it with one
`tool_approval` override.
"""


def build_workspace(
    *,
    include_execute: bool,
    project_port: ProjectWorkspacePort | None = None,
    present_port: FilePresenterPort | None = None,
    previews: bool = False,
    preview_port: SandboxPreviewPort | None = None,
) -> CombinedCapability[Any]:
    """The console tools this agent runs with, and where they work without a runner.

    The tools work in the run's workspace, `ctx.workspace`. The runner opens the
    agent's workspace - a stored document, a container, a cloud sandbox - and
    passes it to the run, which overrides anything here. Where nobody opened
    one - a preview, a test - the run gets an in-memory document that lives
    exactly as long as it does: the honest answer there, rather than an error
    about infrastructure the author did not ask for.

    Args:
        include_execute: Whether the shell is offered at all. Off removes it
            rather than gating it, which is a different decision from "ask
            first" and belongs to whoever configured the agent.
        previews: Whether `open_preview` is offered - the binding's
            `dev_server_preview`. Where the run cannot show one, the tool says so.
    """
    capabilities: list[Any] = [
        StateWorkspace(),
        _console(include_execute=include_execute),
        Toolset(project_tools(project_port)),
        Toolset(present_tools(present_port)),
    ]
    if previews:
        capabilities.append(Toolset(preview_tools(preview_port)))
    return CombinedCapability(capabilities)


@dataclass
class _UploadedPDFReads(WrapperToolset[object]):
    checker: PermissionChecker

    async def _can_read_file(self, workspace: Workspace, path: str, absolute: str) -> bool:
        # Match the console guard's raw, absolute, and symlink-resolved paths.
        paths = (path, absolute, await workspace.realpath(absolute))
        if any(self.checker.check_sync("read", name) != "allow" for name in paths):
            return False
        return not (await workspace.stat(path)).is_dir

    async def call_tool(
        self,
        name: str,
        tool_args: dict[str, object],
        ctx: RunContext[object],
        tool: ToolsetTool[object],
    ) -> object:
        path = tool_args.get("path")
        if name == "read_file" and isinstance(path, str) and path.lower().endswith(".pdf"):
            try:
                companion = await self._text_companion(ctx.workspace, path)
                if companion is not None:
                    result = await super().call_tool(
                        name, {**tool_args, "path": companion}, ctx, tool
                    )
                    # The console returns read failures as text. Successful reads are line-numbered.
                    if not (isinstance(result, str) and result.startswith("Error")):
                        return result
            except OSError, WorkspaceError, HTTPError, ValueError, ModelRetry:
                # Let the console handle the original when the companion is unavailable.
                pass
        return await super().call_tool(name, tool_args, ctx, tool)

    async def _text_companion(self, workspace: Workspace, path: str) -> str | None:
        # The attachment service imports conversation code that loads this capability.
        from app.services.attachments import is_attachment

        base = await workspace.working_dir()
        # Device workspaces expose the native root without advertising a platform.
        paths = workspace.paths if base.startswith("/") else ntpath
        absolute = paths.normpath(paths.join(base, path))
        relative = paths.normcase(paths.relpath(absolute, base)).replace(paths.sep, "/")
        companion = f"{path}.txt"
        if (
            is_attachment(relative)
            and await self._can_read_file(workspace, path, absolute)
            and await self._can_read_file(workspace, companion, f"{absolute}.txt")
        ):
            return companion
        return None


class _WorkspaceConsole(ConsoleCapability):
    def get_toolset(self) -> AbstractToolset[object]:
        toolset = super().get_toolset()
        assert toolset is not None and self.permissions is not None
        return _UploadedPDFReads(toolset, PermissionChecker(self.permissions))


def _console(*, include_execute: bool) -> ConsoleCapability:
    return _WorkspaceConsole(
        # CombinedCapability flattens its children; the container's registry id
        # does not become the console tools' owner in Pydantic AI.
        id="sandbox",
        include_execute=include_execute,
        # So `read_file` on an image returns something a multimodal model can
        # see. Without it an agent cannot look at the chart it just rendered,
        # which is most of the reason to let it render one.
        image_support=True,
        document_support=True,
        # No `descriptions=`: the catalog above shows `TOOL_TEXT[id].summary`
        # and the model reads the rest of the same object, so there is nothing
        # to override and no second copy to drift.
        #
        # `profile="agent"` drops the block written for an agent working in a
        # repository - git, package managers, reading a failed command's output.
        # A workspace here is scratch space deleted with its conversation, so
        # none of it applies, and it was about 240 tokens on every request.
        profile="agent",
        #
        # `permissions=` is what enforces the off-limits paths, as of
        # pydantic-ai-backend 0.2.25. It used to reach only the approval flags and
        # the drop-a-denied-operation's-tools check, so this repository wrapped the
        # backend itself to make the patterns mean anything; vstorm-co/pydantic-ai-backend#97
        # moved that into the library, where it also covers `grep` filtering and
        # the command-argument check, and the wrapper here was deleted.
        permissions=workspace_ruleset(),
        # Nothing in the ruleset is `"ask"`; this is the backstop for one
        # arriving anyway. Refusing beats raising - a raise ends the run, and
        # this platform's own approval gate is what should be asking.
        ask_fallback="deny",
    )
