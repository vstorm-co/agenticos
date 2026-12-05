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
  pointer to connect GitHub.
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
  - Residual risk to document: while the git command runs, another process in
    the same sandbox could read its environment, or rewrite `.git/config`
    between the check and the call; the overrides cover settings that run a
    program, not a URL-scoped `http.<url>.*` written in that window.
- Work owed with it: README, registry entry in `load_builtins()`, 100% coverage
  (pyproject coverage and ty include lists), Builder copy in
  `frontend/messages/{en,pl,de}.json`, `docs/reference/capabilities.md` and its
  translations, `docs/sandbox.md` (workbench has network), CHANGELOG.
- After deploy: enable it on the OPC software team agents and tell them to use
  `git_push` instead of `push_files`.
