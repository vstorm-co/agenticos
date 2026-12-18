---
name: authz-engine-migration
description: >
  Migrate a resource type or action onto the centralized authz engine —
  authorize for one row, then filter_query for lists, then accessible_ids for UI
  flags. Use when working on M7 / filter_query, Q5, replacing resolve_access
  / visible_resource_ids / accessible_ids, adding a named policy, twinning row
  and list predicates, or when the user mentions engine-owned listing, SeeAll,
  or "move this to authorize". Not for day-to-day require() vs resolve_access on
  unchanged paths — use permissions-rbac for that. Not for M0 inventory
  fill/verify — use authz-inventory.
user-invocable: true
---

# Authz engine migration (row → list → ids)

**Plan (source of truth for phases):**
`docs/plans/authz/AGENTICOS_AUTHZ_CENTRALIZATION_PLAN.md` §1 [B], §6 **M7** (F0–F5), §9 Q5

**Carve-out:** `docs/plans/authz/m6/carve_outs.yaml` — Q5 **closed** (M7 **F5**,
`engine-filter-query`, 2026-12-16)

**Sibling skills**

| Skill | Use when |
|---|---|
| `permissions-rbac` | Current gating (`require` / `resolve_access` / `visible_resource_ids`) on **unmigrated** paths |
| `authz-inventory` | M0 YAML only — fill/verify; does not change production code |
| **this skill** | **Moving** a type onto `authorize` / `filter_query` / `accessible_ids` |

## Goal

One named policy per `(action, resource_kind)` with up to three shapes:

| API | Shape | Replaces today |
|---|---|---|
| `authorize(principal, action, target) -> Decision` | one row | `resolve_access`, `readable_kb` / `writable_kb`, domain bools |
| `filter_query(principal, action, query) -> Select` | list SQL | `visible_resource_ids` + `see_all` / grant-id kwargs |
| `accessible_ids(principal, action, resources) -> set[UUID]` | UI batch | `access.accessible_ids` |

**Invariant (every migrated type):**
`authorize` allows ⟺ row ∈ `filter_query` result ⟺ id ∈ `accessible_ids` (same action).

## Order of work (per type — not global)

```text
1. Row:    named policy + authorize(…)           # truth
2. List:   same policy.predicate → filter_query  # SQL twin
3. Flags:  accessible_ids for that action        # UI twin
```

| Do | Do not |
|---|---|
| Finish (or land in the same PR) row `authorize` before `filter_query` for **that** type | Migrate every type’s row path before any list work |
| Slice: KB → agents → workflows → skills → artifacts/secrets/datasets → delete helpers → Q5 (F5) | Ship `filter_query` while detail still only calls `resolve_access` |
| Keep old helpers as one-line shims until inventory search is clean | Implement list as “load all + `authorize` each” |

Map slices to plan phases: **F0** API → **F1** KB → **F2** agents/workflows/skills → **F3** rest → **F4** `accessible_ids` → **F5** Q5 tenant. Details: [references/phases.md](references/phases.md).

## What `filter_query` is (and is not)

**Is:** call site builds a product `Select` (search, sort, limit); engine **ANDs** the authz predicate (or skips reach when `SeeAll`).

**Is not:** engine invents the full query from principal + action alone.
**Is not:** “loosen” a query the call site already narrowed (e.g. `owner_id == me` stays; admin does not get peers’ rows unless the call site omitted that filter).

| Principal case | Engine effect |
|---|---|
| Normal reach | AND owner / visibility / grants |
| `Scope.ALL` | `SeeAll` — do **not** AND reach (product filters remain) |
| No subject / no key | empty (`0=1`), never `SeeAll` |

`None` from today’s `visible_resource_ids` ≡ `SeeAll`. Never collapse to `[]`.

## Call-site patterns

### Row (after migration)

```python
decision = await authz.authorize(
    principal,
    Action.AGENTS_VIEW,  # or COLLECTIONS_VIEW, …
    AgentTarget(...),    # typed target for that resource
)
if not decision.allowed:
    raise AuthorizationError(...)  # or 404 when hide_existence
```

### List (after migration)

```python
q = select(Agent).where(...)  # product filters only — no authz “only mine”
q = await authz.filter_query(principal, Action.AGENTS_VIEW, q)
rows = (await db.execute(q)).scalars().all()
```

### UI flags (after migration)

```python
editable = await authz.accessible_ids(
    principal,
    Action.AGENTS_EDIT,  # often stronger than the list action
    page_rows,
)
# can_edit = row.id in editable
```

## Checklist for one resource type

Full checklist: [references/checklist.md](references/checklist.md). Short form:

1. Inventory call sites (`resolve_access` / `visible_resource_ids` / `accessible_ids` / type bools).
2. Add `Action` + typed target if missing; register named policy.
3. Route detail/mutate through `authorize`; parity with today’s allow/deny.
4. Add SQL `predicate` (`SeeAll` / `Empty`); no search/pagination in the policy.
5. Lists → `filter_query`; drop `see_all` / `shared_ids` from the public path.
6. UI batch → `accessible_ids` when that action’s policy exists.
7. Tests: row ↔ list; `ALL → SeeAll`; anonymous → empty; key ceiling; authz **before** limit/offset.
8. Cleanup helpers for this type; update matrices only if behaviour intentionally changes.

## Code anchors (today)

| Concern | Where |
|---|---|
| Engine / `authorize` | `backend/app/services/authz/engine.py` |
| `Principal`, `Action`, targets | `backend/app/services/authz/types.py` |
| List reach helper | `backend/app/services/access.py` — `visible_resource_ids`, `accessible_ids`, `resolve_access` |
| KB row + list wrapper | `collection_policy.py`, `collection_access.py`, `repositories/knowledge_base.get_accessible` |

`filter_query` / `SeeAll` / `Empty` landed in F0 (`list_reach.py`). Engine `accessible_ids` landed in **F4** (`engine.py`); mapped perms route through the shim in `access.accessible_ids`. `visible_resource_ids` remains a legacy list-reach helper — not used on the `accessible_ids` path.

## Non-goals / traps

- Pre-filter “only mine” for authz and expect admin to widen it.
- Claiming Q5 closed after reach-only (F0–F4). Tenant/admission is **F5**.
- Putting create/approve/etc. into `filter_query` unless the action is **listable**.
- Composing decisions from internal helpers (`owns`, `grant_level`) at call sites — only the engine/policy module.
- Editing M0 inventory as a substitute for migration — inventory records; this skill changes code.

## Done for a slice

- [ ] Detail/mutate on `authorize` for the slice’s actions
- [ ] List on `filter_query` (if listable)
- [ ] UI flags on `accessible_ids` (if used)
- [ ] Parity tests green; old helper callers gone for the slice
- [ ] Plan §6 M7 / `carve_outs.yaml` updated if a phase or Q5 moves
