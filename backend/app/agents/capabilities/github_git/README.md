# github_git

git against GitHub from the agent's sandbox, on the person's own GitHub account:
`git_clone`, `git_fetch` and `git_push`.

## Why

The GitHub MCP server writes a file only by having the model repeat it as tool
arguments. A project pushed that way costs its whole size in output tokens on
every push, and a large one is cut off with the model connection before it
lands. git sends the files itself: a branch of any size moves in one call and
none of it passes through the model.

## Where the credential comes from

The person's own GitHub connection on the MCP servers page (catalog key
`github`), the same one a personal GitHub MCP binding uses. The runner leaves a
`GithubCredentials` under `GITHUB_CREDENTIALS` only when the run has a person to
speak as - the same `personal_mcp_user_id` personal MCP bindings use - and the
token is unsealed when a git call needs it, not when the run starts. A schedule,
an API key or an unlinked channel sender gets no credential and the tools say so.
Revoking the connection stops both the GitHub tools and git.

## How the token stays out of reach

- It reaches git only through the call's environment, as `GIT_CONFIG_*`
  command-line configuration: an `extraheader` scoped to `https://github.com/`.
  It is never on an argument list (the sandbox recorder logs command lines), in a
  file, or in what the model reads; git's output has it removed.
- The person's and the system's git configuration, hooks, credential helpers,
  `fsmonitor` and prompts are switched off for the call.
- `git_fetch` and `git_push` refuse a repository whose `.git/config` sets
  `url.*`, `http.*`, `include*`, `credential.*`, `filter.*`, `protocol.*` or the
  `core` settings that run a program, and one whose `origin` is not github.com.
  They push and fetch to the GitHub URL explicitly, never to the remote's name.
- It never runs in a workspace other people's runs share
  (`WORKSPACE_SHARED_RESOURCE`).

What remains: while one git call runs, another process the agent started in the
same sandbox runs as the same user and could read that call's environment. Give
the connection a fine-grained token limited to the repositories the agent works
on.

## Approval

`git_push` is side-effecting; the binding's Human approval decides whether it
waits. `push_approval: protected_branches` releases pushes of ordinary branches
through `released_when`, so only a push to a branch in `protected_branches` and
every force push still ask.

## What it deliberately does not do

- Hosts other than github.com, or SSH keys.
- Create repositories or pull requests: the GitHub MCP tools do that, and they
  carry their own approvals.
- Store anything: the clone lives in the sandbox like any other file.
