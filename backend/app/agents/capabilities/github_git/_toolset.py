"""Clone, fetch and push GitHub repositories with git, in the run's own sandbox."""

from typing import Any
from urllib.parse import quote

from pydantic_ai.tools import RunContext
from pydantic_ai.toolsets import FunctionToolset
from pydantic_ai.workspaces import CommandResult, SupportsCommands, WorkspaceError

from app.agents.capabilities._failures import steer
from app.agents.capabilities.github_git._credentials import GithubCredentials
from app.agents.capabilities.github_git._git import (
    alternates,
    git_command,
    git_environment,
    hardened_environment,
    listing_environment,
    parse_remote,
    parse_repository,
    redact,
    redactions,
    repository_url,
    unsafe_settings,
    valid_branch,
    valid_directory,
)

GIT_TIMEOUT_SECONDS = 300
MAX_OUTPUT_CHARS = 4000

NEEDS_SHELL = (
    "git needs a sandbox with a shell, and this agent has none. Say so; the "
    "agent's sandbox has to run on a server sandbox with shell commands allowed."
)
SHARED = (
    "This workspace is shared with other people's runs, so a person's GitHub "
    "credential is not used in it. Say so: git with the person's own account only "
    "works in a conversation's own sandbox."
)
NOBODY = (
    "This run has no person's GitHub account to use: routines (scheduled or "
    "triggered runs, even one that runs as its creator), rooms, runs that quote other "
    "people's text, API keys without personal MCP delegation and channel senders who "
    "have not linked an account are never lent one. Say so, and use the GitHub tools or "
    "ask a person to run it from the chat."
)
NOT_CONNECTED = (
    "The person has no working GitHub connection of their own. Tell them to connect "
    "GitHub under MCP servers, choosing their own account, with a token that may "
    "read and write the repositories involved, then ask again."
)


def _clipped(text: str) -> str:
    if len(text) <= MAX_OUTPUT_CHARS:
        return text
    return f"...{text[-MAX_OUTPUT_CHARS:]}"


def _report(result: CommandResult, hidden: tuple[str, ...]) -> str:
    output = redact(f"{result.stdout}\n{result.stderr}".strip(), hidden)
    return _clipped(output) if output else "(no output)"


def build_toolset(credentials: GithubCredentials | None, *, shared: bool) -> FunctionToolset[Any]:
    """The three git tools, bound to the person's credential for this run."""
    toolset: FunctionToolset[Any] = FunctionToolset()

    async def _ready(ctx: RunContext[Any]) -> str | None:
        """Why no git call can run here, or None when one can."""
        if not ctx.workspace.attached or not isinstance(ctx.workspace.backend, SupportsCommands):
            return NEEDS_SHELL
        if shared:
            return SHARED
        if credentials is None:
            return NOBODY
        return None

    async def _secret() -> str | None:
        """The person's token, unsealed for one call; None when they have no working one."""
        token = None if credentials is None else await credentials.token()
        return None if token is None else token.get_secret_value()

    async def _run(
        ctx: RunContext[Any], arguments: list[str], environment: dict[str, str] | None = None
    ) -> CommandResult:
        """One call of the system's git with `arguments`, never a `git` found on `PATH`."""
        return await ctx.workspace.run(
            git_command(*arguments), env=environment, timeout=GIT_TIMEOUT_SECONDS
        )

    async def _origin(ctx: RunContext[Any], path: str) -> tuple[str, str] | str:
        """The repository's GitHub origin, or the reason it cannot be used."""
        remote = await _run(
            ctx, ["-C", path, "remote", "get-url", "origin"], hardened_environment()
        )
        if remote.exit_code != 0:
            return (
                f"`{path}` is not a git repository with an `origin` remote. Clone it with "
                "git_clone, or add the GitHub repository as `origin` first."
            )
        origin = parse_remote(remote.stdout)
        if origin is None:
            return (
                f"The `origin` of `{path}` is not a github.com repository, and the "
                "person's credential is only ever sent to GitHub."
            )
        # Everything git would read here, include files and `config.worktree`
        # with it, and none of the person's or the system's.
        listing = ["-C", path, "config", "--list", "--name-only"]
        settings = await _run(ctx, listing, listing_environment())
        counted = await _run(ctx, ["-C", path, "count-objects", "-v"], hardened_environment())
        if settings.exit_code != 0 or counted.exit_code != 0:
            return f"git could not inspect `{path}`, so the credential is not used in it."
        unsafe = unsafe_settings(settings.stdout.splitlines())
        if unsafe:
            return (
                f"`{path}` sets {', '.join(unsafe)} in its git configuration. Only the "
                "settings git and ordinary work write are allowed while the credential "
                "is in use, because others can run a program or send it somewhere other "
                "than GitHub. Remove them with `git config --unset-all <name>` and call again."
            )
        borrowed = alternates(counted.stdout)
        if borrowed:
            return (
                f"`{path}` borrows objects from {', '.join(borrowed)}, "
                "and git would run in that repository with the credential. Run "
                "`git repack -a -d` and delete `.git/objects/info/alternates`, or clone "
                "afresh with git_clone, then call again."
            )
        return origin

    @toolset.tool
    async def git_clone(
        ctx: RunContext[Any],
        repository: str,
        directory: str | None = None,
        branch: str | None = None,
    ) -> str:
        """Clone a GitHub repository into the workspace with the person's own GitHub account.

        Use it for a private repository, or any repository you will push to: the
        whole history arrives in seconds and nothing passes through you. Work in
        the clone with ordinary shell commands afterwards - edit, `git add`,
        `git commit`, `git checkout -b` need no credential.

        Args:
            repository: The repository as `owner/name`, for example `octo-org/website`.
            directory: Where to clone it, relative to the workspace; the repository's
                name when left out.
            branch: The branch to check out; the repository's default when left out.

        Returns:
            git's own output, with the credential removed, and the directory the
            clone is in - or why no clone was made.
        """
        reason = await _ready(ctx)
        if reason is not None:
            return reason
        parsed = parse_repository(repository)
        if parsed is None:
            return steer(ctx, "`repository` must be `owner/name`, like `octo-org/website`.")
        owner, name = parsed
        target = directory or name
        if not valid_directory(target):
            return steer(ctx, "`directory` must be a relative path in the workspace, without `..`.")
        if branch is not None and not valid_branch(branch):
            return steer(ctx, "`branch` is not a valid branch name.")
        secret = await _secret()
        if secret is None:
            return NOT_CONNECTED
        chosen = ["--branch", branch] if branch else []
        argv = ["clone", *chosen, "--", repository_url(owner, name), target]
        try:
            result = await _run(ctx, argv, git_environment(secret))
        except WorkspaceError as error:
            return f"The clone did not finish: {redact(str(error), redactions(secret))}"
        report = _report(result, redactions(secret))
        if result.exit_code != 0:
            return f"git clone failed (exit {result.exit_code}):\n{report}"
        return f"Cloned {owner}/{name} into `{target}`.\n{report}"

    @toolset.tool
    async def git_fetch(ctx: RunContext[Any], path: str) -> str:
        """Fetch every branch of a cloned repository's GitHub `origin`, with the person's account.

        Use it before you merge, rebase or compare with the remote: afterwards the
        branches are `origin/<name>`, and `git merge` or `git rebase` work on them
        with no credential.

        Args:
            path: The repository's directory, relative to the workspace.

        Returns:
            git's output with the credential removed, or why nothing was fetched.
        """
        reason = await _ready(ctx)
        if reason is not None:
            return reason
        if not valid_directory(path):
            return steer(ctx, "`path` must be a relative path in the workspace, without `..`.")
        origin = await _origin(ctx, path)
        if isinstance(origin, str):
            return origin
        secret = await _secret()
        if secret is None:
            return NOT_CONNECTED
        branches = "+refs/heads/*:refs/remotes/origin/*"
        argv = ["-C", path, "fetch", "--prune", "--", repository_url(*origin), branches]
        try:
            result = await _run(ctx, argv, git_environment(secret))
        except WorkspaceError as error:
            return f"The fetch did not finish: {redact(str(error), redactions(secret))}"
        report = _report(result, redactions(secret))
        if result.exit_code != 0:
            return f"git fetch failed (exit {result.exit_code}):\n{report}"
        return f"Fetched {origin[0]}/{origin[1]}.\n{report}"

    @toolset.tool
    async def git_push(ctx: RunContext[Any], path: str, branch: str, force: bool = False) -> str:
        """Push a local branch to the repository's GitHub `origin`, with the person's account.

        Use it to publish committed work: commit first with ordinary git commands,
        on a branch of its own rather than the default one, then push that branch
        and open the pull request with the GitHub tools. The whole branch goes in
        one call however many files it holds.

        Args:
            path: The repository's directory, relative to the workspace.
            branch: The local branch to push; it is pushed to the branch of the same name.
            force: Overwrite the remote branch's history. Only for a branch you own
                and rewrote; never on a shared or default branch.

        Returns:
            git's output with the credential removed and the address to open a pull
            request from - or why nothing was pushed.
        """
        reason = await _ready(ctx)
        if reason is not None:
            return reason
        if not valid_directory(path):
            return steer(ctx, "`path` must be a relative path in the workspace, without `..`.")
        if not valid_branch(branch):
            return steer(ctx, "`branch` is not a valid branch name.")
        origin = await _origin(ctx, path)
        if isinstance(origin, str):
            return origin
        secret = await _secret()
        if secret is None:
            return NOT_CONNECTED
        refspec = f"refs/heads/{branch}:refs/heads/{branch}"
        overwrite = ["--force"] if force else []
        address = repository_url(*origin)
        argv = ["-C", path, "push", "--porcelain", *overwrite, "--", address, refspec]
        try:
            result = await _run(ctx, argv, git_environment(secret))
        except WorkspaceError as error:
            return f"The push did not finish: {redact(str(error), redactions(secret))}"
        report = _report(result, redactions(secret))
        if result.exit_code != 0:
            return f"git push failed (exit {result.exit_code}):\n{report}"
        # The push named a URL, not the remote, so git kept no tracking ref; this
        # one is local and lets `git status` compare with what was pushed.
        tracking = f"refs/remotes/origin/{branch}"
        await _run(ctx, ["-C", path, "update-ref", tracking, f"refs/heads/{branch}"])
        owner, name = origin
        # `#` and `%` are legal in a branch name; GitHub's compare route takes `/` as is.
        compared = quote(branch, safe="/")
        return (
            f"Pushed `{branch}` to {owner}/{name}.\n{report}\n"
            f"Open a pull request: https://github.com/{owner}/{name}/compare/{compared}?expand=1"
        )

    return toolset
