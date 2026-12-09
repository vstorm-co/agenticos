"""The runner supplies the person's GitHub credential; the capability never looks for one."""

from typing import Protocol, runtime_checkable

from pydantic import SecretStr

GITHUB_CREDENTIALS = "github_git.credentials"
"""Where the runner leaves the :class:`GithubCredentials` for the person this run acts for.

Present only when a person is behind the run - the same `personal_mcp_user_id` a
personal MCP binding speaks as - and the run is not a routine. Absent for a
scheduled or triggered routine, even one that fires as its creator, an API key
without `mcp:personal:use` and a channel sender who has not linked an account.
A delegate is lent its parent's, but git runs only in its parent's sandbox: a
delegate's own workspace holds files and has no shell. A workspace other people's
runs share never uses it.
"""


@runtime_checkable
class GithubCredentials(Protocol):
    """The person's own GitHub token, unsealed only when a git call needs it."""

    async def token(self) -> SecretStr | None:
        """The token of their GitHub connection, or None when they have none that works."""
        ...
