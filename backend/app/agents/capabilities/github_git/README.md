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
token is unsealed when a git call needs it, not when the run starts. A routine
(scheduled or triggered, even one that fires as its creator), a run in a room or
one quoting other people's text (`quoting` in `audience.py`), an API key without
`mcp:personal:use` or an unlinked channel sender gets no credential and the tools
say so. A delegate is lent its parent's, in the parent's sandbox or its own, as
its personal MCP bindings speak as the same person. Revoking the connection stops both the GitHub
tools and git.

An API key with `mcp:personal:use` speaks as its holder, as it does for personal
MCP: binding `github_git` marks `_PersonalMcpDelegation.required`, so the key id
is kept in `AdmittedAs` and a git call parked for approval resumes as the same
person, and `PersonalGithubToken.authority` rechecks the key before every token
read, so a revoked key or scope refuses the next call.

`MCP_SERVER_POLICY_FILE` applies to git too: the connection is checked against the
deployment's and the organization's rule before every token read, so an operator who
blocks GitHub stops git along with the GitHub tools.

## How the token stays out of reach

- It reaches git only through the call's environment, as `GIT_CONFIG_*`
  command-line configuration: an `extraheader` scoped to `https://github.com/`.
  It is never on an argument list (the sandbox recorder logs command lines), in a
  file, or in what the model reads; git's output has it removed.
- The person's and the system's git configuration are switched off for every
  call, and command-line configuration (`_HARDENING` in `_git.py`) overrides
  hooks, credential helpers, prompts, `fsmonitor`, `core.alternateRefsCommand`,
  submodule recursion, push signing and automatic maintenance, and allows no
  transport but HTTPS, so no `ext::` remote or `git-remote-*` helper runs.
- `git_fetch` and `git_push` read every setting git would read in the repository
  (`git config --list --name-only`, include files and `config.worktree` with it)
  and refuse anything outside an allowlist of what git and ordinary work write:
  remotes' `url`/`fetch`, branches' tracking, `user.name`/`user.email` and a few
  formatting choices. An allowlist, because git keeps adding settings that run a
  program (`core.alternateRefsCommand`, `diff.*.textconv`, `filter.*`,
  `remote.*.uploadpack`, `gc.*`, `maintenance.*`, ...). They also refuse a
  repository with alternates (`git count-objects -v`), since git runs in the
  borrowed repository during negotiation, and one whose `origin` is not
  github.com. They push and fetch to the GitHub URL explicitly, never to the
  remote's name.
- A remote's name may only be letters, digits, `.`, `_` and `-`: git reads
  `remote.<name>.*` for the URL a call names, so a remote named after that URL
  would redirect the call.
- git is `/usr/bin/git`, started through `/usr/bin/env -u ...` so the git, TLS
  and loader variables of the sandbox's environment are removed, with `PATH`
  pinned to system directories, `GIT_EXEC_PATH` to `/usr/lib/git-core` and
  `HOME` pointing nowhere. A runtime without git at `/usr/bin/git` cannot use
  the tools.
- It never runs in a workspace other people's runs share
  (`WORKSPACE_SHARED_RESOURCE`).

What remains: the token is inside the sandbox while a git call runs, so anything
the agent ran earlier in the same sandbox may read it then - a process left
running reads the call's environment, and a sandbox user who can write where git
loads programs from replaces them. Built runtimes run as an unprivileged uid
over root-owned system directories; a ready-made image running as root can
replace `/usr/bin/git` itself. Text in a cloned repository can steer the agent
into doing that. A `.git/config` changed between the check and the call is
covered for settings that run a program, not for a URL-scoped `http.<url>.*`.
The planned stronger design is an egress proxy outside the sandbox that adds the
header for github.com, so the token never enters it. Until then, give the
connection a fine-grained token limited to the repositories the agent works on,
never a classic token.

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
