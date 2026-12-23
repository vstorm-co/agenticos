# Per-type migration checklist

Work **one** resource kind (or small family) at a time. Land row + list in the same PR when possible; never list without row for that type.

## 1. Inventory

```bash
# From repo root — narrow to your type
rg -n 'AuthorizationService.*authorize|authz\.authorize' backend/app --glob '*.py'
rg -n 'filter_query' backend/app --glob '*.py'
rg -n 'accessible_ids' backend/app --glob '*.py'
```

Note every service path: detail, mutate, list, UI flags, workers/tools.

Legacy `resolve_access` / `visible_resource_ids` / `access.accessible_ids` are gone (M8). List reach kwargs (`see_all`, reach-`shared_ids`) are gone from production (M9).

## 2. Action + target

- Add `Action` value if missing (`backend/app/services/authz/types.py`).
- Add typed target (facts the policy needs — id, row, org, …).
- Register named policy: `decide` required; `predicate` if **listable**.

## 3. Row → `authorize`

- Replace domain bools on detail and mutate with `authorize`.
- Characterization / matrix: same allow/deny as before (unless fixing a finding with matrix flip).

## 4. Predicate

- SQLAlchemy boolean clause mirroring `decide`.
- Return `SeeAll` when role scope is `ALL`.
- Return `Empty` / `0=1` when no subject or key ceiling blocks the action — **never** `SeeAll`.
- No search, sort, or pagination inside the policy.

## 5. List → `filter_query`

```python
q = select(Model).where(...)  # product only
q = await authz.filter_query(principal, Action.…_VIEW, q)
```

- **M9 (2026-12-21):** no `see_all` / reach-`shared_ids` / `see_all_org` on public service → repo list APIs for migrated types.
- `shared_with_me`: product grant-id narrowing, then `filter_query`.
- Call sites must not pre-narrow “only mine” for authz.

## 6. UI → `accessible_ids`

- Same policy, often a stronger action (`EDIT` while list used `VIEW`).
- Prefer filtering the candidate set in SQL, not N `authorize` calls.

## 7. Tests

- [x] Row ↔ list equivalence on M0 matrix cases for this type
- [ ] `Scope.ALL` → `SeeAll` (admin list not falsely narrowed)
- [ ] Anonymous / no subject → empty
- [ ] Key ceiling: list hides what `authorize` refuses
- [ ] Authz predicate applied **before** `limit`/`offset`
- [x] No assertions on repo reach kwargs (retarget mocks to `filter_query` / execute)

## 8. Cleanup

- [ ] List APIs free of reach-encoding kwargs for this type
- [ ] Update `docs/permissions.md` if structure/behaviour changed
- [ ] If a finding was fixed, flip matrix `expected` in the same PR family as the plan requires
- [ ] If F5 / Q5 moved, update `docs/plans/authz/m6/carve_outs.yaml`
