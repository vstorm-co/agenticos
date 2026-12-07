> **Correction (2026-12-07), after the findings were verified:** **Path 1 (F-201) is not a live defect.** The memory routes, `/memory/mine*` included, are neither public nor assistant routes, so `deps.py:631` refuses every API key before the service runs. Both F-201 and F-202 are latent; this issue is hardening, and open question 2 about `/memory/mine*` falls away. The `ctx.acts_in_person and not ctx.key_internal` change still matters only if keys are ever admitted.

# Memory: API key scopes are ignored when erasing a person and writing wide claims

- Labels: `bug`, `severity:medium`, `effort:s`, `security`
- Type: Bug
- Project: VstormOS (board #168 calls it "AgenticOS, organization project 9, formerly VstormOS")
- Status: Backlog
- Milestone: W18 · Nov 30–Dec 4 (current week; use W19 · Dec 7–11 if filed after 2026-12-04)

Line numbers refer to `3da317803f`.

## Problem

Memory has two places where an API key gets more than its scopes allow.

1. **Erasing a person (live defect).** `DELETE /api/v1/memory/person/{user_id}` erases
   every note and claim that every agent in the organization holds about one person,
   plus their memory-maintenance runs and briefings. The service lets a caller erase
   themselves with only `ctx.user_id == user_id`, and an API key's context has
   `user_id` set to the key's issuer. *Scenario:* a member issues a key with only
   `agents:run` for a script, and the key leaks. Whoever holds it calls
   `DELETE /memory/person/<issuer id>` and gets 200. Everything the organization's
   agents remember about the issuer is gone, and it cannot be undone. The same key gets
   403 for any other member, because that branch goes through `ctx.has(...)`, which
   applies key scopes.
2. **Wide claim writes from a run (latent, not reachable today).** `_may_write_wide`
   decides whether a run may correct or share a claim at project or organization
   scope. It rebuilds the run's person with `acting_member`, which has no `key_scopes`,
   so it would answer with the issuer's whole role. *Scenario:* an Owner issues an
   `agents:run` key and starts a run on an agent with memory. If that run reached
   `share_memory(..., to="organization")`, the check would pass on the Owner's
   `context:edit` even though the key does not have it. **Traced end to end:** a keyed
   run cannot reach this today (see below). The check is still wrong, and only one
   unrelated audience rule keeps it closed.

### Reachability of path 2 (traced)

A run started with an API key or an OAuth or MCP token (`ApiKeyService` always sets
`api_key_id`, `api_key.py:482`) is admitted with
`derive_audience(..., via_api_key=ctx.api_key_id is not None)`
(`agent_runner.py:5162`, `:5789`). That sets `RunAudience.user_id = None`
(`audience.py:167`). A resumed run restores the same audience from
`admitted_as.audience_user_id` (`agent_runner.py:6203`, `:8900-8901`). With
`user_id is None` and no room:

- `readable_claim_scopes` returns `[]` (`memory_scope.py:119-120`). So
  `_claim_scopes` returns `_NO_STORE` (`_toolset.py:316`), and both `correct_memory`
  and `share_memory` stop there.
- `correct_memory` also refuses on `audience.user_id is None` (`_toolset.py:460`).

Workflow agent nodes started by a key rebuild the key's context with `api_key_id`
(`workflow_execution/dispatcher.py:377-389`), so the same audience rule applies.
Result: **F-202 is not reachable end to end today.** `RunAudience.writes_memory`
defaulting to `True` does not matter: the tools stop on the missing person or scopes
first. Two things keep this path closed, and neither of them is the authority check:

- the audience rule in `derive_audience`, and
- the fact that `share` checks `deps.run_person`, not `audience.user_id`. It is safe
  only because a keyed run's readable scopes are empty.

If either rule changes, for example if API runs are allowed to read organization
claims, the authority check falls back to the issuer's whole role. #2899 (LM-3) makes
these calls park for approval. That reduces the risk but does not fix the check.

## The rule being enforced

A key never does more than its scopes allow. This also applies to self-service
actions on the key's own issuer and to work done inside a run the key started. A key
is "a script the person handed a credential to rather than the person"
(`audience.py:164-166`). It reaches the issuer's personal state only when the issuer
explicitly issued it for that purpose (`personal:consent`, through
`AuthContext.acts_in_person`). Inside runs, memory already follows this rule
(audience nulling, `extraction.py:181`). The HTTP erase path and the authority check
do not.

## Change list

| `file:line` | Symbol | Today | Change to | Why |
|---|---|---|---|---|
| `backend/app/services/memory/facade.py:493` | `MemoryService.forget_person` | `if ctx.user_id != user_id and not ctx.has(Perm.MEMBERS_MANAGE)`: the self branch passes for any credential of the issuer | Self branch allowed only if `ctx.acts_in_person and not ctx.key_internal`; otherwise `AuthorizationError`. Keep the `MEMBERS_MANAGE` branch unchanged | Closes the leaked read-only key erasure. `acts_in_person` is true for a session and for an external key or MCP token with `personal:consent` (`permissions.py:652-677`). `not key_internal` is needed because `acts_in_person` returns `True` early for a platform run credential carrying `source_conversation_id` (`permissions.py:669-670`, set in `api_key.py:327-335`). Without it, a prompt-injected agent in the person's private chat could erase their whole memory irreversibly |
| `backend/app/services/memory/facade.py:485-492` | `forget_person` docstring | "A person may always erase themselves" | State that erasing yourself needs a session or a key issued with `personal:consent`, and that agent run credentials cannot | API contract lives in docstrings |
| `backend/app/api/routes/v1/memory.py:180-187` and module docstring `:15-22` | `forget_person` route | Says "somebody erasing themselves" with no mention of keys | Add the key condition (`personal:consent`) to the route docstring, which generates the API reference. No `require(...)`: the decision stays in the service | Keeps the generated API reference accurate. A route gate would refuse sessions that have no matching role permission |
| `backend/app/services/memory/_runtime.py:147-179` | `_may_write_wide` | `member = await acting_member(...)`, built from membership only, `key_scopes` never applied | Take `run_id: UUID \| None`. When the run's `AgentRun.key_scopes` is not `None`, narrow with `replace(member, key_scopes=ceiling)` before `scope_for(CONTEXT_EDIT)` and `resolve_access(PROJECTS_EDIT)`. Use the same conversion as `_run_owner_context` (`agent_runner.py:3998-4015`) | Makes the authority check enforce the key ceiling itself, not depend on the audience rule. `AgentDeps` does not carry `key_scopes`, so the run row is the only source |
| `backend/app/services/memory/_runtime.py:220-225` | `correct` → `_may_write_wide` | Passes `run_person=author_user_id` only | Also pass `run_id=run_id` (already a parameter of `correct`) | Feeds the run's key ceiling into the check |
| `backend/app/services/memory/_runtime.py:257-266`, `:294-296` | `share` | No `run_id` parameter; `_may_write_wide(..., run_person=run_person, ...)` | Add `run_id: UUID \| None` and pass it to `_may_write_wide` | Same reason; `share` has no run identity today |
| `backend/app/agents/capabilities/memory_files/_toolset.py:519-526` | `share_memory` | `runtime.share(...)` without `run_id` | Pass `run_id=deps.run_id` | Supplies the new argument |
| `docs/data-protection.md:386` (plus `.pl.md`, `.de.md`, `.es.md`) | Erasure table row | "(the person, or `members:manage`)" | "(the person, signed in or through a key issued with `personal:consent`, or `members:manage`)"; re-stamp the translations | Documented behaviour changes. `check_docs_i18n.py` gates on stale translations |
| `docs/api.md:69`, `docs/permissions.md:96` (plus translations) | `personal:consent` paragraph | Covers approving personal routines and watches only | Add "and erasing the issuer's own memory" | The scope's meaning widens. Operators decide key scopes from this text |

9 rows.

## What must NOT change

- **A signed-in person erasing their own memory.** `acts_in_person` is true for a
  session (`api_key_id is None and key_scopes is None`). This is the GDPR self-service
  path (#2898, #1594) and must not need any role permission.
- **`members:manage` erasing a colleague.** It already applies key scopes through
  `ctx.has`. Keep it as it is.
- **No route-level `require(...)`.** Self-erasure is not a role action; a gate would
  refuse a Viewer's session.
- **Session-started runs.** A run with no `key_scopes` must give the same
  `_may_write_wide` result as today: `context:edit` at ALL for organization,
  `projects:edit` via `resolve_access` for project. Narrowing applies only when the
  run row has `key_scopes`.
- **The audience rule** (`audience.py:167`) and `extraction.py:181`. They stay as
  they are. The fix adds a second barrier and does not replace them.
- **`acting_member` itself** (`access.py:381`). It is shared with phone calls,
  workflows, background tasks and telephony. Narrow at the memory call site, not in
  the shared helper.

## Tests to add

- `backend/tests/test_memory_service.py::TestForgettingAPerson`:
  - a key context with `{agents:run}` erasing its issuer gets `AuthorizationError`,
    and the repositories are not called;
  - a key with `personal:consent` succeeds for its issuer and is refused for another
    member without `members:manage`;
  - an internal run credential with `source_conversation_id` set is refused;
  - the existing session case (`test_anybody_may_erase_themselves`) still passes.
- An API test through the app: `DELETE /api/v1/memory/person/{own id}` with an
  `agents:run` key returns 403 and leaves the notes and claims in place. The same call
  with a session returns 200.
- `_runtime` unit tests:
  - `share` and `correct` with a `run_id` whose `AgentRun.key_scopes` lacks
    `context:edit` get `ShareRefused` for an organization target, even though the
    issuer's role holds it;
  - with `context:edit` in the key scopes, they succeed;
  - for a project target, `resolve_access` is called with the narrowed context;
  - a run without `key_scopes` behaves as before.
- `backend/tests/test_memory_claims_tools.py`: add tests that pin the reachability
  result. With the audience a keyed run gets (`derive_audience(..., via_api_key=True)`),
  `share_memory` and `correct_memory` return the no-store refusal and never call
  `runtime.share` or `runtime.correct`.

## Structural follow-up

Self-service memory actions should go through one named policy, "the caller is the
person, acting in person", and not inline `ctx.user_id == user_id` checks (M3/M4 of
the centralization plan). A run's principal should come from the M1/M2 principal
service, which carries the key narrowing, and should not be rebuilt from the person
by `acting_member`.

## Supersedes

F-201, F-202 (`docs/plans/authz/m0/findings.yaml`; rule entries R-002, R-003 in
`rules.yaml`). Related, closed: #2899 (LM-3, approval parking for wide corrections),
#2421 (same class for background jobs), #2898 (personal data deletion), #1594
(self-service memory view).

## Open questions

1. **Scope for erasure.** Should erasure reuse `personal:consent`, whose docstring
   (`permissions.py:142`) is about consenting to personal sources, or get a dedicated
   scope? Reusing it is the smallest change. A dedicated scope keeps "approve
   routines" separate from "irreversibly erase".
2. **Sibling self-service endpoints.** The other `/memory/mine*` endpoints let any key
   reach its issuer's personal memory regardless of scopes: `GET /mine`,
   `PATCH /mine/{id}`, `PATCH /mine/{id}/content`, `DELETE /mine/{id}`,
   `GET /claims/mine`, `POST /claims/mine/{id}/correct`,
   `POST /claims/mine/{id}/retract` (`facade.py:96`, `:196`, `:222`, `:318`, `:350`,
   `:386`). This contradicts `audience.py:164-166`. Same rule, not in F-201 as filed.
   Extend this issue, or file separately?
3. **Impersonation.** Other `acts_in_person` callers also check
   `current_impersonator() is None` (`watches.py:157`, `agent_registry.py:4235`).
   Should an app admin impersonating a member be able to erase that member's memory
   through the self branch?
4. **Narrow or refuse.** For a keyed run, should `_may_write_wide` narrow to the key's
   scopes (proposed above, matching `_run_owner_context`)? Or should it refuse
   outright, matching `extraction.py:181`?
