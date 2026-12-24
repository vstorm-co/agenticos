# `.claude/` — what lives here

Agent configuration for this repository. `AGENTS.md` at the root is the always-loaded
brief; everything here is loaded on demand. `CLAUDE.md` is a relative link to it.
Codex discovers the same skills through `.agents/skills`; OpenCode supports these
compatibility paths directly. There is one skill source, not a separate copy per
coding agent. On systems that do not check out symlinks, enable Git symlink support
or read the canonical paths from `AGENTS.md` explicitly.

```
.claude/
  rules/       path-scoped conventions, matched by the `paths` in each file's frontmatter
  skills/      task-scoped guidance, selected by the `description` in SKILL.md
  commands/    slash commands (/add-endpoint, /fix-issue, /review)
  references/  task-specific procedures linked from AGENTS.md (issue triage)
  settings.json          permission allowlist, committed
  settings.local.json    per-machine, not shared
```

## The division of labour

**`docs/` is the single copy of how the system works.** It is both the published site
and the repository's engineering notes, on purpose — a second copy written for a
different reader is a copy that disagrees.

So nothing here restates `docs/`. A skill **routes** to the page and adds what a page
does not carry: which shape the work should take, which invariant is easy to break, and
which failures are silent. When a skill and a doc disagree, verify the relevant code, configuration and
current user instructions before correcting the stale guidance.

**`rules/` is about a file you are editing.** Shapes, naming, layer boundaries. Each
file declares `paths` so it applies where it is true.

**`skills/` is about a task you are doing.** Each has a `description` written as
triggers — the phrasings a request actually arrives in, including the symptoms of the
bugs it covers.

## Skills can be more than one file

```
skills/agent-capability/
  SKILL.md                              the entry — short, decision-shaped
  references/registry-contract.md       loaded only when the detail is needed
  references/approval-and-overrides.md
```

`SKILL.md` stays small enough to be worth loading every time; the depth sits in
`references/` and is opened when the task reaches it. That is the same progressive
disclosure the product's own skills use (`docs/skills.md`) — twenty skills cost almost
nothing until one is relevant.

## The skills

| Skill | For |
|---|---|
| `agent-capability` | A tool the model can call; a capability; approval; tool renames |
| `native-integration` | Native product APIs, account authority and shared capability/workflow operations |
| `workflow-node` | Typed node contracts, execution effects, retries and stored graph compatibility |
| `agent-spec` | Changing `AgentSpec`, `SPEC_VERSION`, publish validation, YAML |
| `permissions-rbac` | Any authorization work. `require()` vs `resolve_access` |
| `authz-inventory` | Filling or verifying the M0 authorization inventory in `docs/plans/authz/m0/` |
| `vault-secrets` | Any credential at rest; secret kinds; leak review |
| `mcp-connections` | MCP servers, the catalog, OAuth, prefixing |
| `rag-knowledge` | Ingestion, retrieval, connectors, parsers |
| `channel-bot` | Telegram / Slack / Mattermost, mentions, webhooks |
| `background-task` | The job queue, schedules, the worker, and the in-process handoff |
| `alembic-migration` | Schema changes and backfills |
| `backend-tests` | The four test layers and the 100% platform gate |
| `e2e-tests` | Playwright journeys and seeded fixtures |
| `frontend-feature` | Pages, data layer, stores, i18n, permission-hiding |
| `project-docs` | The mkdocs site, diagrams, icons, `--strict` |
| `dev-stack` | Bring up, switch, or reset the local Docker dev stack for one checkout |
| `dev-refresh` | Reload a running local stack after a pull, rebase, or edit |
| `dev-agent` | Stacked dev/design branches, a merged design PR gate, then local tests → review → implement → review |
| `pr-comments` | Fetching and systematically addressing PR review threads |
| `pr-description` | Writing a consistent, structured PR description from a diff |
| `resolve-changelog-conflict` | A `CHANGELOG.md` merge conflict, detecting this repo's own entry format |
| `review-map` | A private visual PR walkthrough for a reviewer, projected onto the architecture map |
| `ste-writing` | Rewriting prose — docs, PR descriptions, error messages — into plain, controlled English |
| `vstorm-code-review` | The multi-stage, convergent code-review pipeline (`/vstorm-code-review`) |

## Keeping this honest

A skill that names a file, a flag or a command is a claim about the codebase, and a
stale claim is worse than no skill — it is confidently wrong. Two rules:

1. **Verify before writing.** Run the command, read the module, check the path.
2. **When a rename or a removal lands, grep here.** `assistant.py`,
   `CHANNEL_ENCRYPTION_KEY`, `UserRole` and `search_knowledge_base` all survived in this
   directory long after they left the code.

## Commit messages

`type(scope): summary`, Conventional Commits, enforced by a `commit-msg` hook. The
types, the scope vocabulary, what belongs in a body, and how to reference an issue
are in `AGENTS.md` under *Git*. The scope names the subsystem; it is not a fixed
list enforced by the hook.

`make install` wires both hook types. Plain `pre-commit install` wires only
`pre-commit`, and the subject check would silently never run.

## The docs-drift hook

`settings.json` registers a **Stop** hook running `scripts/docs_drift.py`. When a turn
ends with changes under a path some `docs/` page describes, and nothing under `docs/`
moved, it names the pages owed.

A reminder, never a gate — it always exits 0. A refactor with no behaviour change and
a test-only change legitimately owe nothing, and a check that blocked those would be
routed around within a week. The trigger map lives in the script; `AGENTS.md` under
*Documentation* points to it and provides the topic-to-page index.

Run it by hand any time: `python3 scripts/docs_drift.py`. Review or disable the hook
with `/hooks`.
