"""Showing a web app the agent runs in its workspace, live, beside the chat (#3184).

An agent can write an app and run its dev server, but nothing let the person
see it: the server listens inside a container with no published port. This tool
asks the runner's port to serve that port on a host of its own; the console
opens it in a Preview tab. Offered only when the binding turns previews on.
"""

from typing import Protocol, runtime_checkable

from pydantic_ai.toolsets import FunctionToolset

from app.agents.capabilities._registry import CapabilityToolInfo

SANDBOX_PREVIEW_RESOURCE = "sandbox_preview"

OPEN_PREVIEW_TOOL = CapabilityToolInfo(
    id="open_preview",
    description="Show a web app you run in this workspace, live, in a Preview tab beside the chat.",
    side_effecting=False,
    read_only=False,
)


@runtime_checkable
class SandboxPreviewPort(Protocol):
    async def open_preview(self, port: int, *, path: str, title: str | None) -> str: ...


def preview_tools(previews: SandboxPreviewPort | None) -> FunctionToolset[object]:
    tools: FunctionToolset[object] = FunctionToolset()

    async def open_preview(port: int, path: str = "/", title: str | None = None) -> str:
        """Show a web app you run in this workspace, live, in a Preview tab beside the chat.

        Start the server first with execute, detached and logging to a file so the
        command returns while the server keeps running, for example
        `nohup npm run dev -- --port 5173 > /tmp/dev.log 2>&1 &`. It must listen on
        127.0.0.1 or 0.0.0.0 inside the workspace. The people in this chat see the
        app and use it themselves; you do not see what they do. Opening a preview
        closes the one opened before. A preview lasts a limited time; call this
        again to reopen it.

        Args:
            port: The port the server listens on inside the workspace.
            path: Where the app opens, such as `/` or `/dashboard`.
            title: A short name for the tab, such as "Todo app".

        Returns:
            JSON with the preview's state (`ready`, `starting`, `stopped`, `error`)
            and what to do next, or an actionable refusal.
        """
        if previews is None:
            return (
                "Live previews are shown only in web chat, in a conversation with its own "
                "sandbox container. Tell the person how to run the app instead."
            )
        return await previews.open_preview(port, path=path, title=title)

    tools.add_function(open_preview)
    return tools
