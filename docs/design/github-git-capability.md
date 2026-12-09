# Git for GitHub from the agent's sandbox

Status: agreed with the maintainer on 2026-12-03 and implemented as the
`github_git` capability; `docs/reference/capabilities.md#github-git` describes
what shipped.

## Problem

Agents push code to GitHub through the GitHub MCP server's `push_files`, which
makes the model re-emit every file as tool-call arguments: slow, expensive, and
cut off by the model connection on a whole project (run 7bdee5a3 failed with
`peer closed connection` mid-push). The `workbench` sandbox runtime already has
network access and `git`; it only lacks a credential the model never sees.

## Decisions

- New capability (working id `github_git`) with two tools:
  `git_fetch` (clone, fetch, pull, ls-remote; read-only) and `git_push`
  (side-effecting).
- Credential: the running person's own personal GitHub MCP connection
  (catalog key `github`), resolved at tool-call time, following the personal
  coding account precedent (`app/services/personal_coding.py:167-185`):
  `mcp_connection_repo.list_user_scoped_by_catalog_key` then
  `resolve_auth_headers` (`app/services/mcp_connection.py:858`, handles token
  and OAuth). Person = the run's `personal_mcp_user_id`; no person, no token, refuse with a
  pointer to connect GitHub. A routine never gets one, even a trigger that fires
  as its creator: its review admitted particular connections, while the lookup
  takes the default one. A delegate is lent its parent's, as its personal MCP bindings speak as the same
  person, but git runs only in the parent's sandbox: a delegate's own workspace
  holds files and has no shell, so the tools say they need one there.
- Push approval, chosen by the maintainer as a combination: the binding's Human
  approval gates `git_push`, and `push_approval: protected_branches` releases a
  push of an ordinary branch through the registry's `released_when`, so only a
  push to a listed protected branch and every force push still ask. A fixed
  list was chosen over asking GitHub for the default branch: the gate decides
  from the call's arguments alone, with no network call before the approval.
- Token handling:
  - Passed only in the git command's environment, never argv, file or
    transcript: `GIT_CONFIG_COUNT` with
    `http.https://github.com/.extraheader=AUTHORIZATION: basic <x-access-token:token>`,
    plus `GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM=1`,
    `core.hooksPath=/dev/null`, empty `credential.helper` and `core.askPass`,
    `GIT_TERMINAL_PROMPT=0`.
  - Before a network operation in an existing repository, refuse any key in
    `git config --list --name-only` (includes and `config.worktree` with it)
    outside an allowlist of what git and ordinary work write, and refuse a
    repository with alternates (`git count-objects -v`). Revised after review
    on #3791: the first cut was a blocklist that let
    `core.alternateRefsCommand` run a shell command with the token in the
    environment. Every call also overrides `core.alternateRefsCommand`,
    submodule recursion, push signing and automatic maintenance, and sets
    `protocol.allow=never` with only HTTPS allowed.
  - An API key with `mcp:personal:use` that binds `github_git` retains its
    key id in `AdmittedAs` exactly as a personal MCP binding does, so a git
    call parked for approval resumes as the same person, and the key is
    rechecked before every token read (also from review on #3791).
  - Output passed through `coding_agent/_redaction.redact_text` with the token;
    consider adding `ghp_`/`github_pat_` patterns to `app/core/redaction.py`.
  - Refuse in a shared workspace (`WORKSPACE_SHARED_RESOURCE`), as the coding
    agent does.
  - Remote names in the allowlist are `[A-Za-z0-9._-]+`: git reads
    `remote.<name>.*` for the URL a call names, so a remote named
    `https://github.com/owner/name.git` would redirect the call and the token.
  - git runs as `/usr/bin/env -u <git, TLS and loader variables> /usr/bin/git`,
    with `PATH=/usr/sbin:/usr/bin:/sbin:/bin`, `GIT_EXEC_PATH=/usr/lib/git-core`
    (Debian's package, which the shipped runtimes install) and `HOME=/nonexistent`.
    A runtime without git at `/usr/bin/git` cannot use the tools.
  - The token is inside the sandbox while a git call runs, and that is the
    exposure: anything the agent ran earlier in the same sandbox may read it
    during a git call - a process left running reads the call's environment, and
    a sandbox user who can write where git or its helpers are loaded from
    replaces them. Built runtimes run as uid 10001 (`SANDBOXD_SANDBOX_UID`) over
    root-owned system directories, which the pinned paths rely on; a ready-made
    image runs as whatever user it names, and as root nothing inside the sandbox
    stops it replacing `/usr/bin/git`. Text in a cloned repository can steer the
    agent into doing exactly that. A `.git/config` rewritten between the check
    and the call is covered for settings that run a program, not for a
    URL-scoped `http.<url>.*`.
  - Planned stronger design, out of scope here: an egress proxy outside the
    sandbox adds the `Authorization` header to requests for github.com, so the
    token never enters the sandbox. Until then, the connection should hold a
    fine-grained token limited to the repositories the agent works on.
- Work owed with it: README, registry entry in `load_builtins()`, 100% coverage
  (pyproject coverage and ty include lists), Builder copy in
  `frontend/messages/{en,pl,de}.json`, `docs/reference/capabilities.md` and its
  translations, `docs/sandbox.md` (workbench has network), CHANGELOG.
- After deploy: enable it on the OPC software team agents and tell them to use
  `git_push` instead of `push_files`.
