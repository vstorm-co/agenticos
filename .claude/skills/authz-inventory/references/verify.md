# Mode `verify`

Input: one file and one area. Output: each `draft` entry either `verified` or with
a `disagreements` item.

You must not be the agent that filled these entries. If you have the filler's
context or summary, stop and report that a fresh agent must verify.

## Steps

1. Read `docs/plans/authz/m0/README.md` in full.
2. Run `uv run python3 ../scripts/authz_inventory_check.py --area <area>` from
   `backend/`. If it reports errors for your file and area, do not verify. Report
   the errors and stop: a malformed entry goes back to a filler.
3. For each `draft` entry of your file and area:
   1. Open the `location` and read the enclosing function **before** you read the
      entry's judgment fields.
   2. Write down your own value for each judgment field, from the code.
   3. Compare with the entry. Then open every `evidence` ref and check that its
      line shows what `shows` says.
   4. All the same, and every judgment has evidence: set `status: verified` and
      `verified_by: agent:<area>-verifier`.
   5. Anything different, or a judgment without supporting evidence: add a
      `disagreements` item `{by, field, note, resolved: false}`. In `note`, give
      your value and the line that supports it. Leave `status: draft`.
4. Run the validator again, then report.

## Rules

- **Never change the filler's values**, even when you are sure. The maintainer
  settles disagreements. Your job is to make them visible.
- Missing evidence is a disagreement, even when the value looks right.
- `unclear` and `unknown` cannot be verified. Add a disagreement with your value if
  you can decide it. Otherwise leave the entry as it is and list it in the report.
- You may add a finding that the filler missed (`F-###`, `issue: pending`), but
  point to it only from your disagreement note, not from the entry's fields.

## Spot checks

Check these regardless of how the entries read:
- **`rule_hits` with `not_a_check` or `duplicates_require`:** open at least one in
  five. A real rule recorded as noise disappears from every later milestone.
- **`construction_sites` with `membership_rechecked: yes`:** the evidence must show
  an actual read of the active membership, not only a role being passed on.
- **Matrix cases:** the evidence line must be on the path from `entry_point` to the
  refusal or the allowed result, not only somewhere in the same file.

## Report

```text
file: <file>   area: <area>
verified: <n>
disagreements: <n> — <ID: field, one line each>
left unverified: <IDs and why>
findings proposed: <F-IDs and summary>
spot checks: <how many opened, how many changed the outcome>
```
