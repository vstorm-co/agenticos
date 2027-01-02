---
name: authz-engine-migration
description: >
  Migrate a resource type or action onto the centralized authz engine —
  authorize for one row, then filter_query for lists, then accessible_ids for UI
  flags. Use when adding a named policy, twinning row and list predicates,
  moving a leftover access check onto the engine, or when the user mentions
  engine-owned listing, SeeAll, or "move this to authorize". Not for day-to-day
  require() vs authorize — use permissions-rbac. Not for M0 inventory
  fill/verify — use authz-inventory.
user-invocable: true
---

# Authz engine migration (row → list → ids)

**Remaining paths:** `docs/plans/authz/REMAINING_DATA_PATHS.md`

**Sibling skills**

| Skill | Use when |
|---|---|
| `permissions-rbac` | Day-to-day gating: `require` / `authorize` / `holds` |
| `authz-inventory` | M0 YAML only — fill/verify; does not change production code |
| **this skill** | **Moving** a type or leftover rule onto `authorize` / `filter_query` / `accessible_ids` |

Keep today's allow and deny. If a move would change a result, stop and ask.

## Goal

One named policy per `(action, resource_kind)` with up to three shapes:

| API | Shape |
|---|---|
| `authorize(principal, action, target) -> Decision` | one row |
| `filter_query(principal, action, query) -> Select` | list SQL |
| `accessible_ids(principal, action, resources) -> set[UUID]` | UI batch |

**Invariant:** `authorize` allows ⟺ row ∈ `filter_query` result ⟺ id ∈
`accessible_ids` (same action).

`Auth` / call sites take a `Principal`. Resolve it once through
`PrincipalService` and pass it through.

## Order of work (per type)

```text
1. Row:    named policy + authorize(…)
2. List:   same policy.predicate → filter_query
3. Flags:  accessible_ids for that action
```

| Do | Do not |
|---|---|
| Finish row `authorize` before `filter_query` for **that** type | Migrate every type’s row path before any list work |
| Keep today's allow and deny unless a finding PR flips the matrix | Change who may share, open, or list as part of a move |
| Ask a named Action when the call is a resource decision | Turn every `PrincipalService.holds` lookup into an Action |

Leftover paths are in `REMAINING_DATA_PATHS.md`.

## What `filter_query` is

The call site builds a product `Select` (search, sort, limit). The engine ANDs
the authz predicate, or skips reach when `SeeAll`.

The engine does not invent the full query from principal + action alone. It does
not loosen a query the call site already narrowed (`owner_id == me` stays).

| Principal case | Engine effect |
|---|---|
| Normal reach | AND owner / visibility / grants |
| `Scope.ALL` | `SeeAll` — do not AND reach (product filters remain) |
| No subject / no key | empty (`0=1`), never `SeeAll` |

Conversation sidebar, search, and open stay three reaches. Workspace listing
and workspace open stay two reaches.

## Call-site patterns

### Row

```python
decision = await authz.authorize(
    principal,
    Action.AGENTS_VIEW,
    AgentTarget(...),
)
if not decision.allowed:
    raise AuthorizationError(...)  # or 404 when hide_existence
```

### List

```python
q = select(Agent).where(...)  # product filters only
q = await authz.filter_query(principal, Action.AGENTS_VIEW, q)
rows = (await db.execute(q)).scalars().all()
```

`shared_with_me`: narrow with grant ids in the product `where`, then
`filter_query`.

### UI flags

```python
editable = await authz.accessible_ids(
    principal,
    Action.AGENTS_EDIT,
    page_rows,
)
```

## Checklist for one resource type

Full checklist: [references/checklist.md](references/checklist.md).

1. Inventory call sites (`authorize` / `filter_query` / `accessible_ids` / leftover helpers).
2. Add `Action` + typed target if missing; register named policy.
3. Route detail/mutate through `authorize`; keep today's allow/deny.
4. Add SQL `predicate` (`SeeAll` / `Empty`); no search/pagination in the policy.
5. Lists → `filter_query`.
6. UI batch → `accessible_ids` when that action’s policy exists.
7. Tests: row ↔ list; `ALL → SeeAll`; anonymous → empty; key ceiling; authz **before** limit/offset.
8. Update `docs/permissions.md` and `REMAINING_DATA_PATHS.md` if a path moves.

## Code anchors

| Concern | Where |
|---|---|
| Engine / `authorize` / `filter_query` / `accessible_ids` | `backend/app/services/authz/engine.py` |
| `Principal`, `Action`, targets | `backend/app/services/authz/types.py` |
| Principal resolution | `backend/app/services/authz/principals.py` |
| List predicate helpers (internal) | `backend/app/services/authz/list_reach.py` |
| `ResourceType`, grant mins, misc | `backend/app/services/access.py` — not list/row resolution |
| KB row + list | `authz/collection_policy.py`, `collection_access.py` |
| Conversation open / change / list / batch | `authz/conversation_policy.py` |
| Custom-role manage / define / assign | `authz/custom_role_policy.py` |
| Memory | `authz/memory_policy.py` |
| Workspaces | `authz/workspace_policy.py` |
| Leftover named Actions | `authz/leftover_policy.py` |

## Traps

- Pre-filter “only mine” for authz and expect admin to widen it.
- Claiming full tenant coverage or peeling `get_active_organization`.
- Putting create/approve into `filter_query` unless the action is listable.
- Composing decisions from internal helpers (`owns`, `grant_level`) at call sites.
- Editing M0 inventory as a substitute for migration.
- Chat share stays owner-only in `ConversationShareService`. Standard share asks the type’s edit Action.
- Collapsing conversation sidebar, search, and open into one reach.

## Done for a slice

- [ ] Detail/mutate on `authorize` for the slice’s actions
- [ ] List on `filter_query` (if listable)
- [ ] UI flags on `accessible_ids` (if used)
- [ ] Parity tests green
- [ ] `docs/permissions.md` and `REMAINING_DATA_PATHS.md` updated if a path moves
