---
name: authz-inventory
description: Fill or verify the M0 authorization inventory in docs/plans/authz/m0/ — AuthContext construction sites, authorization rules outside resolve_access, past authorization bugs, findings and characterization matrices. Use for "fill the inventory for area X", "verify the routines entries", "inventory the rule hits", "add matrix cases for approvals", "split the inventory between agents", and when scripts/authz_inventory_check.py reports errors. Modes - fill <file> <area>, verify <file> <area>, coordinate.
user-invocable: true
---

# Authorization inventory (M0)

**Read `docs/plans/authz/m0/README.md` first.** It is the contract: every file, field,
allowed value and decision rule. This skill does not repeat it. It says how to do
the work and where it goes wrong. The plan behind it is
`docs/plans/authz/AGENTICOS_AUTHZ_CENTRALIZATION_PLAN.md` §6, M0.

M0 changes **no production code**. A bug you find becomes a finding (`F-###`) in
`findings.yaml`. It is fixed in a separate PR, never here.

## Modes

| Mode | Arguments | Read next |
|---|---|---|
| `fill` | a file (`construction_sites`, `rule_hits`, `rules`, `bugs`, `matrices/<area>`) and an area | `references/fill.md` |
| `verify` | the same | `references/verify.md` |
| `coordinate` | none | the section below |

An agent that filled entries must not verify them. Verification needs a fresh
agent with no context from the filler. Otherwise it checks its own reasoning
instead of the code.

## The validator

From `backend/`:

```bash
uv run python3 ../scripts/authz_inventory_check.py --area <area>   # errors, and which hits are still open
uv run python3 ../scripts/authz_inventory_check.py --complete      # every hit has an entry
uv run python3 ../scripts/authz_inventory_check.py --final         # and everything is verified and tested
```

Run it after every batch. It catches mechanical errors: schemas, IDs, anchors,
evidence lines, areas and coverage. It cannot tell whether a judgment is right.
Passing it means the entry is well formed, not that it is correct.

## What goes wrong

- **The judgment comes from the name, not the code.** `member.role` is a fresh
  lookup only if `member` was read from the database in that call path at that
  moment. Follow the variable back to where it was assigned.
- **A guessed matrix result.** `expected` is what the code does **today**. If you
  cannot trace it to a refusal or an allowed path, leave the case out. Do not
  write what seems right.
- **Real rules hidden as `not_a_check`.** An `is_app_admin` or `owner_user_id ==`
  that changes what someone may do is a rule, even inside a helper with a harmless
  name.
- **Fixing instead of recording.** Do not edit `backend/app/`. Do not loosen a
  check in the validator to make an entry pass. Do not change line numbers to
  match moved code without updating `meta.commit` for the whole file.
- **Working outside the assignment.** Change only entries of your file and area.
  Two agents editing the same YAML file at once lose each other's work. The
  coordinator merges, or the agents run one after another on one file.

## Coordinate

1. Run the validator with no arguments. Note the coverage per search.
2. Count the open hits per area with `--area <name>` for each area in
   `searches.yaml → areas`.
3. Plan one filler per (file, area) pair. Merge small areas into one agent
   (fewer than about 10 hits). Split large ones, for example `rule_hits` in area
   `other`, by search ID.
4. Start fillers that write to **different files** in parallel. Fillers that write
   to the same file run one after another, or each works in its own worktree and
   you merge the entries afterwards.
5. When a (file, area) pair has no validator errors, start a **new** verifier for
   it. Give it only the skill and the arguments, not the filler's summary.
6. Collect the `disagreements` and the proposed findings. The maintainer settles
   them and files the issues. Agents do not file GitHub issues.

The prompt for a sub-agent can be this short, because the skill carries the rest:

```text
Use the authz-inventory skill in mode `fill` for file construction_sites, area routines.
Report in the format the skill gives.
```
