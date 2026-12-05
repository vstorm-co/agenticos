"""The runner supplies the person's GitHub credential; the capability never looks for one."""

from typing import Protocol, runtime_checkable

from pydantic import SecretStr

GITHUB_CREDENTIALS = "github_git.credentials"
"""Where the runner leaves the :class:`GithubCredentials` for the person this run acts for.

Absent when nobody is talking - a schedule, an API key, a channel sender who has
not linked an account - which is the same rule a personal MCP binding follows:
there is no one whose GitHub this could be.
"""


@runtime_checkable
class GithubCredentials(Protocol):
    """The person's own GitHub token, unsealed only when a git call needs it."""

    async def token(self) -> SecretStr | None:
        """The token of their GitHub connection, or None when they have none that works."""
        ...
