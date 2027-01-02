---
description: Review code changes against project conventions
---

Review the scope requested by the user. For a branch review, include committed
changes relative to the PR base (or the merge base with the target branch), plus
relevant staged and unstaged changes. State the base and scope reviewed.
Review without editing files unless fixes were requested.

Read the change in the context of the system, not as a diff. For each file, check:

**Authorization** — the half that breaks silently
- `require(...)` on routes with no `{id}` only. A `{id}` route with a role gate
  refuses a Viewer holding an explicit grant, before `AuthorizationService.authorize` can widen it
- Decisions on one row in the service, via `AuthorizationService.authorize(...)` on a `Principal`
- Listings call `filter_query(...)` so the engine ANDs the same reach the row check uses
- Per-row UI flags call `accessible_ids(...)`. A permission lookup stays `PrincipalService.holds`
- Call sites do not build `Principal(...)`. Resolve it through `PrincipalService`
- Org-scoped rows: is the tenant actually constrained, in the schema and not only in a
  `WHERE`?

**Architecture**
- Routes call services, never repositories
- Services raise domain exceptions, never HTTPException
- Repositories: `db.flush()` + `db.refresh()`, **never** `db.commit()`
- `Annotated` aliases from `deps.py`, not raw `Depends()` in signatures
- Route return type `-> Any`, `response_model` does the serialization

**Secrets**
- Everything at rest goes through `app/core/vault.py`. A second encryption mechanism is
  the defect the vault was built to remove
- No plaintext in a response, a log line, an audit entry or a spec. `SecretStr` on every
  secret-bearing field
- A capability declares a secret *kind*; a binding names the instance

**Agent changes**
- A new tool declared in `@register(tools=...)`, or it cannot be gated or renamed
- The capability module in `load_builtins()`
- A capability `id` unchanged
- A spec field change: does an **old stored document** still load? Narrowing a rule on a
  JSON-stored field needs a data migration in the same change

**Types and style**
- Full hints; no `Any` escape hatch, no `# type: ignore` / `ty: ignore` without a
  comment saying what holds it true
- `str | None`, not `Optional[str]`; `datetime.now(UTC)`; `secrets.compare_digest`
- Imports ordered stdlib → third-party → local
- No debug code, commented-out code, or a TODO with no issue

**Tests**
- Does a new behaviour have a test that would fail without it?
- Is the **refusal** covered, and cross-tenant?
- Right layer: a constraint needs `tests/integration/`, a route gate needs `tests/api/`
- Platform-layer module added to **both** lists in `pyproject.toml`
- No test that passes with the implementation deleted

**Docs** — behaviour changed means the page changed, in this change. Run
`python3 scripts/docs_drift.py`; it names the pages owed. A refactor with no
behaviour change owes nothing — say so rather than editing a page for the sake of
it. The trigger map is in `scripts/docs_drift.py`; the topic index is in
`AGENTS.md` under *Documentation*.

Run checks relevant to the changed code and any suspected defects. Use frontend
checks for frontend changes and backend checks for backend changes; do not treat a
backend-only test run as verification of the frontend. Reuse available results for
the same revision where appropriate and report any checks not run.

Report findings with `file:line` references, most severe first, each with the concrete
failure it causes. Say plainly if you found nothing worth changing.
