# Full coverage gap (post M7 F5)

**Full coverage** = every tenant **data access** is one of: `authorize` | `filter_query` | `accessible_ids` | Postgres RLS | **allowlisted non-authz** (attribution/audit stamps, etc.).
Then constructor/`org:act` door may be peeled. M7 F5 did **not** claim this.

Grounded in worktree `authz-principals-m5` (`rg` / small scripts, 2026-12-17).

[M8: Retire the three legacy access helpers](../AGENTICOS_AUTHZ_CENTRALIZATION_PLAN.md#m8-retire-the-three-legacy-access-helpers)
targets row, list and batch migration. Passing its deletion check does not establish full tenant coverage.

## Surfaces — now vs done

| Surface | Now (fact) | To assume full coverage |
|---|---|---|
| **Door HTTP/WS** | `get_active_organization` membership; `get_path_org_context` admits non-member app admin (`role=""`) | Inventory green → optional peel; path-org admin product rule stays unless redesigned |
| **Door deferred** | Only `for_trigger_fire` + `for_workflow_dispatch` call `Action.ORG_ACT` (2 sites) | Peel those calls only after every data access is gated |
| **List engine** | `LISTABLE` = **12** view/run actions; **18** `await …filter_query(` in services | No list reads tenant rows without `filter_query` (or RLS) |
| **List shims** | **15** files still take `see_all=` (services: trigger, facade, conversation, scoring, workflow_stats, artifact, sandbox_workspace + matching repos) | Each → product `Select` + `filter_query`; delete kwargs — tracked as **[M9](../AGENTICOS_AUTHZ_CENTRALIZATION_PLAN.md#m9-retire-list-reach-kwargs)** |
| **`shared_with_me`** | Agents/skills/artifacts/context/datasets/KB skip `filter_query` on this branch | Keep product narrowing and apply engine reach |
| **Row engine** | **9** `AuthorizationService.authorize` / `authz.authorize` call sites (shareable detail + approvals/gaps + 2× `org:act`) | All row gates go through `authorize` (includes `_admitted` on migrated shareable/KB) |
| **Row legacy** | **191** awaited `resolve_access` calls across **92** files, including engine and KB policy | Zero dependencies; function deletable |
| **UI batch** | **100** calls to `access.accessible_ids` across **41** files; **30** `(type,perm)` → engine via `ACTION_FOR_PERM` | All callers use engine `accessible_ids`; old wrapper and fallback deletable |
| **`visible_resource_ids`** | Definition + **1** caller (unmapped branch inside `access.accessible_ids`) | Delete |
| **Perm catalog** | **50** `Perm` values; **20** not in `ACTION_FOR_PERM` (org/admin/runs/audit/keys/… — mostly not shareable-batch) | Shareable/UI-batch perms all mapped; org-level stays `holds` / named actions |
| **Tenant SQL** | Plan ≈2200; **~2380** `ctx.organization_id` refs (+ **26** `principal.organization_id`) | Each access: engine/RLS **or** allowlist “stamp/filter only, door assumed” |
| **Routes** | **142** route modules; plan: **79** plain `Auth` / no `require` (heuristic today: ~88 Auth-ish, ~59 `require*`) | No tenant read/write behind ungated Auth |
| **Other domains** | Memory, channels, telephony, MCP, evals, invitations, budgets, … (M0 matrices; not M7 `LISTABLE`) | Per-type: row policy → list if needed → call sites |
| **Attribution / subject** | Fact accessor (plan ~556); must **not** become `authorize` | Explicit allowlist |
| **RLS** | None in alembic | Optional belt; not required if inventory proves Python/engine coverage |

## Peel-door checklist

1. Inventory classifies every data access: **engine | RLS | allowlisted non-authz**.
2. Every engine decision admits via `_admitted` (member ∨ correct live bypass).
3. Drop duplicate door `org:act` / membership choke only if product accepts (or keep as defense-in-depth).

## Out of scope of “gap closed by M7”

F0–F5: list reach + tenant AND on listables + admission on migrated shareable/KB `authorize` + Q5 `engine-filter-query`. Door and ~2k org filters remain **on purpose**.
