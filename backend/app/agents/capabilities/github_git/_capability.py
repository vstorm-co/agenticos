"""git against GitHub from the agent's sandbox, on the person's own GitHub account.

The GitHub MCP server can write a file, but only by having the model repeat it
as tool arguments: a project becomes thousands of output tokens per push, and a
long enough push is cut off with the model connection. git sends the files
itself, so these tools move a whole branch in one call and nothing of it passes
through the model.
"""

from dataclasses import dataclass, field
from typing import Any

from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.tools import AgentDepsT
from pydantic_ai.toolsets import AbstractToolset

from app.agents.capabilities.github_git._credentials import GithubCredentials
from app.agents.capabilities.github_git._toolset import build_toolset

INSTRUCTIONS = (
    "You can clone, fetch and push GitHub repositories with git_clone, git_fetch and "
    "git_push, as the person you are working for. Prefer them to file-by-file GitHub "
    "tools for moving code: clone, work and commit in the workspace with ordinary git "
    "commands, push a branch of its own with git_push, then open the pull request with "
    "the GitHub tools. Never push to the default branch unless the person asked for it, "
    "and never put a token, password or credential URL in a command."
)


@dataclass
class GithubGit(AbstractCapability[AgentDepsT]):
    """git with the person's GitHub credential, which the model never sees."""

    credentials: GithubCredentials | None = field(default=None, repr=False)
    shared: bool = False
    _toolset: AbstractToolset[Any] | None = field(
        default=None, init=False, repr=False, compare=False
    )

    def get_instructions(self) -> str:
        return INSTRUCTIONS

    def get_toolset(self) -> AbstractToolset[Any]:
        if self._toolset is None:
            self._toolset = build_toolset(self.credentials, shared=self.shared)
        return self._toolset
