"""Showing an existing file as a card in the chat, without copying it (#3686).

A script run through `execute` writes a workbook, a PDF or a document straight to
disk, and nothing in the transcript said so: only `write_file` and `edit_file` drew
a card. Rewriting a binary through `write_file` to get one corrupts it. This tool
names the file where it already is; the runner's port checks it exists and answers
a reference the console draws as Open / Download.
"""

from typing import Literal, Protocol, runtime_checkable

from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.workspaces import WorkspaceUnavailableError

from app.agents.capabilities._registry import CapabilityToolInfo
from app.core.exceptions import AppException

PRESENT_FILE_TOOL = CapabilityToolInfo(
    id="present_file",
    description="Show an existing file under your answer as a card with Open and Download.",
    side_effecting=False,
    read_only=True,
)


@runtime_checkable
class FilePresenterPort(Protocol):
    async def present(self, path: str, *, project: bool = False) -> str: ...


async def presented(port: FilePresenterPort | None, path: str, *, project: bool) -> str:
    """The port's reference, or a sentence the model can act on."""
    if port is None:
        return "Files cannot be shown as cards on this run."
    try:
        return await port.present(path, project=project)
    except AppException as error:
        return error.message
    except (PermissionError, WorkspaceUnavailableError) as error:
        return str(error)
    except FileNotFoundError, NotADirectoryError:
        return "No file exists at that path. List its folder and use the exact path."


def present_tools(port: FilePresenterPort | None) -> FunctionToolset[object]:
    tools: FunctionToolset[object] = FunctionToolset()

    async def present_file(
        path: str, location: Literal["workspace", "project"] = "workspace"
    ) -> str:
        """Show an existing file under your answer as a card with Open and Download.

        Use it for a deliverable already saved - a workbook, PDF, document or image
        a script wrote with execute - instead of describing where it is. The card
        refers to the stored file: nothing is copied, moved or rewritten, and the
        person opens it with their own access. Present final results only, not
        scratch or intermediate files. Never rewrite a binary file to get a card.

        Args:
            path: The file's path. For `workspace`, as ls or the command that wrote
                it gives it; for `project`, relative to the project's root
                (a file a command wrote under PROJECT_DIR is that path without it).
            location: `workspace` for the files the file tools and commands use
                now; `project` for the selected project's shared files.

        Returns:
            JSON naming the file's origin, path and size, or an actionable refusal.
        """
        return await presented(port, path, project=location == "project")

    tools.add_function(present_file)
    return tools
