# Per-type migration checklist

Work **one** resource kind (or small family) at a time. Land row + list in the same PR when possible; never list without row for that type.

## 1. Inventory

```bash
# From repo root / backend as appropriate
rg -n 'resolve_access\(' --glob '*.py' | rg -i 'agent|workflow|skill|…'   # narrow to type
rg -n 'visible_resource_ids\(' --glob '*.py'
rg -n 'accessible_ids\(' --glob '*.py'
```

Note every service path: detail, mutate, list, UI flags, workers/tools.

## 2. Action + target

- Add `Action` value if missing (`backend/app/services/authz/types.py`).
- Add typed target (facts the policy needs — id, row, org, …).
- Register named policy: `decide` required; `predicate` if **listable**.

## 3. Row → `authorize`

- Replace `resolve_access` / `readable_kb` / `writable_kb` / domain bools on detail and mutate.
- Thin shim OK: old helper calls `authorize` once so untouched callers compile.
- Characterization / matrix: same allow/deny as before (unless fixing a finding with matrix flip).

## 4. Predicate

- SQLAlchemy boolean clause mirroring `decide`.
- Return `SeeAll` when role scope is `ALL` (today’s `visible_resource_ids` → `None`).
- Return `Empty` / `0=1` when no subject or key ceiling blocks the action — **never** `SeeAll`.
- No search, sort, or pagination inside the policy.

## 5. List → `filter_query`

```python
q = select(Model).where(...)  # product only
q = await authz.filter_query(principal, Action.…_VIEW, q)
```

- Drop `see_all` / `shared_ids` / `see_all_org` from the public service → repo API.
- Call sites must not pre-narrow “only mine” for authz.

## 6. UI → `accessible_ids`

- Same policy, often a stronger action (`EDIT` while list used `VIEW`).
- Prefer filtering the candidate set in SQL, not N `authorize` calls.

## 7. Tests

- [ ] Row ↔ list equivalence on M0 matrix cases for this type
- [ ] `Scope.ALL` → `SeeAll` (admin list not falsely narrowed)
- [ ] Anonymous / no subject → empty
- [ ] Key ceiling: list hides what `authorize` refuses
- [ ] Authz predicate applied **before** `limit`/`offset`

## 8. Cleanup

- [ ] No production callers of old helpers for this type
- [ ] Update `docs/permissions.md` if structure/behaviour changed
- [ ] If a finding was fixed, flip matrix `expected` in the same PR family as the plan requires
- [ ] If F5 / Q5 moved, update `docs/plans/authz/m6/carve_outs.yaml`
