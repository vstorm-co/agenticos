# Per-type migration checklist

Work **one** resource kind (or small family) at a time. Land row + list in the
same PR when possible; never list without row for that type.

## 1. Inventory

```bash
rg -n 'AuthorizationService.*authorize|authz\.authorize' backend/app --glob '*.py'
rg -n 'filter_query' backend/app --glob '*.py'
rg -n 'accessible_ids' backend/app --glob '*.py'
```

Note every service path: detail, mutate, list, UI flags, workers/tools.
Call sites take a `Principal`. Remaining leftover paths are in
`docs/plans/authz/REMAINING_DATA_PATHS.md`.

## 2. Action + target

- Add `Action` value if missing (`backend/app/services/authz/types.py`).
- Add typed target (id, row, org, …).
- Register named policy: `decide` required; `predicate` if listable.

## 3. Row → `authorize`

- Replace domain bools on detail and mutate with `authorize`.
- Same allow/deny as before, unless a finding PR flips the matrix.

## 4. Predicate

- SQLAlchemy boolean clause mirroring `decide`.
- Return `SeeAll` when role scope is `ALL`.
- Return `Empty` / `0=1` when no subject or key ceiling blocks the action.
- No search, sort, or pagination inside the policy.

## 5. List → `filter_query`

```python
q = select(Model).where(...)  # product only
q = await authz.filter_query(principal, Action.…_VIEW, q)
```

- `shared_with_me`: product grant-id narrowing, then `filter_query`.
- Call sites must not pre-narrow “only mine” for authz.

## 6. UI → `accessible_ids`

- Same policy, often a stronger action (`EDIT` while list used `VIEW`).
- Prefer filtering the candidate set in SQL, not N `authorize` calls.

## 7. Tests

- [ ] Row ↔ list equivalence
- [ ] `Scope.ALL` → `SeeAll`
- [ ] Anonymous / no subject → empty
- [ ] Key ceiling: list hides what `authorize` refuses
- [ ] Authz predicate applied **before** `limit`/`offset`

## 8. Cleanup

- [ ] Update `docs/permissions.md` if structure/behaviour changed
- [ ] Update `docs/plans/authz/REMAINING_DATA_PATHS.md` if a leftover path moved
- [ ] If a finding was fixed, flip matrix `expected`
