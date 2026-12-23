# M7 phases ↔ migration slices

Source: `docs/plans/authz/AGENTICOS_AUTHZ_CENTRALIZATION_PLAN.md` §6 M7, §6 M9.

| Phase | What you ship | Skill focus |
|---|---|---|
| **F0** | `filter_query` API, `SeeAll`/`Empty`, registry `predicate`, one shim (e.g. KB `listing_view_reach`) — **done 2026-12-16** | Engine surface; do not migrate all call sites yet |
| **F1** | KB vertical: `accessible_select` + `filter_query` on `list_accessible`; no `listing_view_reach`/`see_all_org` on public list path; `Empty` = non-org only — **done 2026-12-16** | Full checklist on **collections** only |
| **F2** | Shareable predicate + `AGENTS/WORKFLOWS/SKILLS_VIEW`; primary registry/skills lists on `filter_query`; F2.1 presence + group sharing — **done 2026-12-16**. *(Historical: triggers/facade/stats shimmed reach via repo kwargs until M9.)* | Per-type: row then list for each |
| **F3** | Artifacts/secrets/datasets/projects/context/events/tables + leftover service sites — **done 2026-12-16** | Same checklist; inventory search clean |
| **F4** | Engine `accessible_ids`; mapped perms on engine batch — **done 2026-12-16** | UI twin via engine; M8 removed `access.accessible_ids` shim |
| **F5** | Engine tenant predicate on listables; row admission on migrated shareables/KB; no RLS; HTTP/deferred `org:act` retained — **done 2026-12-16** (`engine-filter-query`) | Q5 carve-out closed; not “reach only” |
| **M9** | Drop repo `see_all` / reach-`shared_ids` / `see_all_org`; product `Select` → `filter_query` → execute — **done 2026-12-21** | Retarget tests still asserting old kwargs; `shareable_list_reach` stays in `authz/` |

| Layer | Centralizes | Closes Q5? |
|---|---|---|
| F0–F4 | Reach inside an admitted org | No |
| F5 | Tenant on listables (+ row admission on migrated types) | Yes (carve-out) |
| M9 | List **encoding** only (not door peel / full coverage) | No |

M6 may exit with Q5 open; **Q5 closed 2026-12-16** via F5. Do not claim every data access is engine-gated or that constructor `org:act` was removed — see `carve_outs.yaml`.
