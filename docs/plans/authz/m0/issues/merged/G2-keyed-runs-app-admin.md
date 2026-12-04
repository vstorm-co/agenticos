# Keyed runs re-read the app admin flag from the user row, not the key

- Labels: `bug`, `severity:medium`, `effort:s`, `security`
- Type: Bug
- Project: VstormOS (board: AgenticOS, organization project 9)
- Status: Backlog
- Milestone: W18 · Nov 30–Dec 4 (current week; W19 · Dec 7–11 if filed later)

Line numbers checked against `3da317803f` (unchanged from `ec18eab3cf`, which the
per-finding drafts cite).

## Problem

A run started with an API key is supposed to act with the authority of that key:
the issuer's current role, narrowed to the key's scopes, and the app admin flag only
when the key is an external MCP OAuth grant that carries `deployment:admin`. Two
places that recheck a keyed run's authority mid-run rebuild the person with
`member_context`, which copies `is_app_admin` from the user row. In project tools
(`ProjectRunAuthority.actor`) that value overwrites the key-derived one, so an app
admin who is a plain Member and runs an agent through the API with an ordinary key
holding `projects:use` can open any project in the organization (`Scope.ALL`), when
the same request from a Member session is refused. When a catalog-discovered
delegate is called (`_catalog_delegate_access`), the code compares the two values.
Because they always differ, every catalog delegate call from that app admin's keyed
run fails with "Delegation authority changed; start a new run" although nothing
changed. Both behaviours contradict `docs/permissions.md:662` ("ordinary API keys
never inherit it").

## The rule being enforced

- **R-072** (`api_key.py:463-467`, `:481`): a key context holds `is_app_admin` only
  when the issuer is an app admin now *and* the key is an OAuth (MCP) grant, not
  internal, with `deployment:admin` in its scopes. No other key of an app admin
  holds the flag.
- **Monotonic recheck**: a mid-run recheck can narrow the run's authority (role
  change, membership loss, revoked key, revoked flag). It must never widen it
  beyond what the run was admitted with. The existing precedent is
  `embedding_probe_call.py:56` and `:67`:
  `is_app_admin=admitted.is_app_admin and current.is_app_admin`.
- **Like-for-like recheck**: a keyed run's current authority comes from
  `ApiKeyService.context_for_key` (as `ProjectRunAuthority.actor` and
  `api_runs._context` already do). It does not come from `member_context`.

## Change list

| `file:line` | symbol | today | change to | why |
|---|---|---|---|---|
| `backend/app/services/run_project_workspace.py:101` | `ProjectRunAuthority.actor` | `return replace(original, role=member.role, is_app_admin=member.is_app_admin)`. This overwrites the key-derived flag that line 88 set with the user row's flag. | `is_app_admin=original.is_app_admin and member.is_app_admin` (keep `role=member.role`). | This is F-209. For a keyed run `original` already carries the key's flag, which is false for every key except an MCP `deployment:admin` grant. For a session run the AND keeps today's value and still drops a flag revoked mid-run. The AND can only narrow. |
| `backend/app/services/run_project_workspace.py:88` | `ProjectRunAuthority.actor` (key branch) | `is_app_admin=current.is_app_admin`: the current key's flag replaces the admitted one. | `is_app_admin=original.is_app_admin and current.is_app_admin` | This makes the key branch monotonic, like `key_scopes` (intersected at 89-95) and `key_internal` (ANDed at 96). Today it cannot widen in practice, because a key's flag can only appear if the issuer is promoted mid-run on an OAuth admin grant. The AND makes "never widen" structural rather than incidental. |
| `backend/app/services/agent_runner.py:3464-3468` | `_catalog_delegate_access.check` | `current = await member_context(...)` for every run, keyed or not. | When `ctx.api_key_id` is set, `current = await ApiKeyService(db).context_for_key(ctx.api_key_id, organization_id=ctx.organization_id)`, then refuse if `current.user_id != ctx.user_id`, as `run_project_workspace.py:80-86` does. Otherwise keep `member_context` and its `None` refusal. | This is F-210. The check must compare like with like: the key's current authority for a keyed run, and the member's for a session run. A bonus: a key revoked mid-run then stops catalog delegate calls, as it already stops project tools. Today this check never looks at the key. |
| `backend/app/services/agent_runner.py:3469-3470` | `_catalog_delegate_access.check` | `if current.role != ctx.role or current.is_app_admin != ctx.is_app_admin: raise AuthorizationError("Delegation authority changed; start a new run")` | Keep the refusal on `current.role != ctx.role`. Do not refuse because the flags differ. Narrow the flag instead (next row). See open question 1 for refusal on loss. | After the previous row, the flags match for an unchanged keyed run. A strict `!=` on the flag is fragile anyway. If group 1 makes `member_context` stop carrying the flag, every catalog delegate call from an app admin's session run would hit this refusal, which is the mirror image of F-210. |
| `backend/app/services/agent_runner.py:3471-3476` | `_catalog_delegate_access.check` | `replace(current, api_key_id=..., key_scopes=ctx.key_scopes, key_internal=ctx.key_internal)`. `is_app_admin` comes from `current`, and only the equality check above stops it from widening. | Add `is_app_admin=ctx.is_app_admin and current.is_app_admin`. Keep `key_scopes=ctx.key_scopes` and `key_internal=ctx.key_internal`. Intersecting with the current key's scopes is optional, as in `run_project_workspace.py:89-95`. | The context passed to `AgentRegistryService.get` must not hold more than the run was admitted with, whatever `current`'s origin. Without this AND, dropping the flag comparison would turn F-210 into F-209: the delegate would be resolved as an app admin. |
| `backend/tests/test_subagent_resolution.py:2587-2630` | `test_discovered_delegate_authorization_reloads_membership_and_retains_key_ceiling` | The `app-admin-changed` case builds a **keyed** ctx (`api_key_id` set) with `is_app_admin=True`, mocks only `member_context` returning False, and expects a refusal. | Mock `ApiKeyService.context_for_key` for the keyed cases. Replace `app-admin-changed` with the cases listed under Tests below. | Its premise, a keyed run whose flag is compared against the user row, is the bug. As written, the test would pass the new code only by accident, or break. |

Count: 5 production rows and 1 existing-test row.

## What must NOT change, and why

- `api_key.py:463-467` and `:481` (`ApiKeyService._caller`). This is the correct
  rule (R-072) that both sites should follow. Do not loosen it to "any key of an app
  admin". `docs/permissions.md:662` and `docs/mcp.md:1733` document it.
- `access.member_context` in this issue. Its `is_app_admin` contract belongs to group
  1 (F-107). This issue must give correct results whether or not group 1 lands
  first. The ANDs above make that true.
- The other refusals in both checks: no subject or publisher fallback, issuer
  mismatch, inactive membership, role change (including promotion; R-083), a
  delegate that is unpublished or no longer runnable, and the `projects:read`
  granted-scope gate at `run_project_workspace.py:71`. These are deliberate and
  tested.
- Key scope handling: the intersection at `run_project_workspace.py:89-95`,
  `key_internal` ANDed at `:96`, and `_catalog_delegate_access` keeping
  `ctx.key_scopes`. The key's ceiling must still apply on top of whatever role and
  flag result.
- Session runs of an app admin (no `api_key_id`). They keep the flag they were
  admitted with in both places, and lose it if the user row's flag is revoked
  mid-run. Whether a session run should carry the flag at all is group 1's question.
- `personal_mcp_context` (`api_key.py:435-449`) and the root-and-delegates personal
  MCP check above `_catalog_delegate_access` (`agent_runner.py:~3430-3454`). Both
  already rebuild from the key.

## Interaction with group 1 (F-107, no person acting)

Group 1 removes `is_app_admin` from work that runs with no person acting (the M2
maintainer rule, 2026-12-04), and `member_context` is on its list. If group 1 makes
`member_context` return `is_app_admin=False`:

- The F-209 effect disappears by side effect. This change still matters, because
  the AND states the rule at the site rather than relying on `member_context`.
- F-210 would **not** be fixed. A keyed run's flag (false) would then equal the user
  row's (false), but an app admin's *session* run (`ctx.is_app_admin=True` from
  `deps.py:1545`) and an MCP `deployment:admin` keyed run would fail every catalog
  delegate call. The F-107 draft says its fix "also resolves F-209 and F-210". That
  is true only together with the 3469-3476 rows of this issue.

Either order works with the ANDs. Landing this issue first keeps both checks correct
whatever group 1 decides about `member_context`. If a queued API run (`api_runs.py`,
no person acting) must drop the flag under group 1, that happens where the run's
context is admitted. The AND here then carries the drop into project tools and
delegates without further change.

## Tests to add

Unit tests with mocked services, next to the existing tests in
`backend/tests/test_run_project_workspace.py` (around 1240-1300:
`test_project_actor_intersects_admitted_and_current_key_permissions`,
`test_project_actor_cannot_gain_internal_key_authority`) and
`backend/tests/test_subagent_resolution.py:2587`.

1. `ProjectRunAuthority.actor`, parametrized over admitted flag × key's current flag
   × user row flag, for a keyed ctx. The result is `admitted and key and row`. In
   particular, admitted False, key False and row True gives `is_app_admin is False`.
   This is the F-209 regression. Mark it `@pytest.mark.security`, matching how the
   suite marks tenant and scope refusals.
2. `ProjectRunAuthority.project` for the same keyed app admin (role `member`, key
   with `projects:use`) on a project not shared with them: `project_for_workspace`
   receives a ctx whose `scope_for(Perm.PROJECTS_USE)` is `Scope.SHARED`, not `ALL`.
3. `ProjectRunAuthority.actor` for a session run: admitted True and row True stays
   True; admitted True and row False becomes False (revoked flag drops); admitted
   False and row True stays False.
4. `_catalog_delegate_access` for a keyed run: `context_for_key` is awaited and
   `member_context` is not. An unchanged role with key flag False, admitted flag
   False and user row True passes, and `AgentRegistryService.get` receives
   `is_app_admin=False`. This is the F-210 regression. A key that now resolves to
   another issuer is refused. A revoked key (`AuthenticationError` from
   `context_for_key`) is refused before `get`.
5. `_catalog_delegate_access` for a session run: role changed means refused; a
   `None` member means refused; admitted True and current False passes with
   `is_app_admin=False` passed to `get` (or is refused, depending on open question 1).
   Admitted False and current True never passes `True` to `get`.
6. Optional integration test (`backend/tests/integration/`, real Postgres): a real
   app admin user who is a Member, a real ordinary API key with `agents:run` and
   `projects:use`, and an `AuthContext` from `ApiKeyService.authenticate`.
   `ProjectRunAuthority.project` on an unshared project raises, and a shared one
   opens. Nearest fixtures: `tests/integration/test_mcp_oauth.py`, which builds
   `deployment:admin` grants.

After landing, set `existing_tests` on R-112 and R-083 in
`docs/plans/authz/m0/rules.yaml` and update their descriptions and
`forbid_condition`. R-083's text still describes the always-refusing keyed case.

## Structural follow-up

In M2, both sites take their principal from the M1 principal service
(`for_agent_tool`). That method rebuilds a keyed run through `context_for_key` and
a session run through `member_context`, and applies the "narrow, never widen" AND
once, so callers stop assembling `replace(..., is_app_admin=...)` by hand. The same
pattern is copied today in `run_project_workspace.py`, `agent_runner.py` and
`embedding_probe_call.py`.

## Supersedes

F-209 (R-112) and F-210 (R-083).

## Open questions

1. When the app admin flag is revoked mid-run, should a catalog delegate call be
   refused ("authority changed; start a new run", as a role change is today) or
   continue as a plain member? This draft narrows rather than refuses, for two
   reasons: it is robust to group 1's `member_context` change, and project tools
   already narrow. If maintainers prefer refusal, refuse only when
   `ctx.is_app_admin and not current.is_app_admin`, and only after this issue's
   keyed branch exists. Without it, keyed and session values cannot be compared.
2. Should `_catalog_delegate_access` also intersect `key_scopes` with the current
   key's scopes, as `ProjectRunAuthority.actor` does? Today it keeps the admitted
   scopes. Scopes on a key do not change after issue, as far as the code shows, so
   this is consistency rather than a fix.
3. Other run-time sites rebuild the run's person with `member_context` and, for a
   keyed run, inherit the user-row flag in the same way. Examples:
   `artifact.py:1935` (`run_person`), `agents/platform_approval.py:31`,
   `memory/extraction.py:404` and `approvals.py:645` (`_may_remember`, which
   refuses keyed ctx at `:633`). These have no key context to AND with, so they are
   left to group 1's `member_context` contract. Confirm that group 1's change covers
   them for keyed runs, or list them there.
