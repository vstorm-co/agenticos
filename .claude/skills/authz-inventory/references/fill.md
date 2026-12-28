# Mode `fill`

Input: one file and one area. Output: `draft` entries for every open hit in that
area, and no validator errors.

## Steps

1. Read `docs/plans/authz/m0/README.md` in full, and the section for your file twice.
2. Run `uv run python3 ../scripts/authz_inventory_check.py --area <area> --complete`
   from `backend/`. The `no entry for <file>:<line>` lines labelled with your file
   (`construction_sites (S-01)`, `rule_hits (S-1x)`) are your work list. Lines
   for other files belong to other fillers.
3. Work in batches of about 10 hits. For each hit:
   1. Open the file and read the **whole enclosing function**, and its callers if
      the hit depends on an argument.
   2. Fill the **fact** fields first: `location` (copy the line as `anchor`),
      `area` (the value the validator reports), `fields_set`, `kind`.
   3. Then fill the **judgment** fields. Add one `evidence` ref per judgment, at the
      line that proves it, with a one-sentence `shows`.
   4. Set `filled_by: agent:<area>-filler` and `status: draft`.
4. Run the validator after each batch. Fix every error before the next batch.
5. Stop when the validator reports no errors with `--complete` for your area, or
   when you cannot continue. Then report.

Use the next free ID. Find it from the highest existing ID in the file. Do not
renumber existing entries.

## Per file

**`construction_sites`**
- `role_source` and `membership_rechecked` matter most, because they decide whether
  stale authority can act. Follow `role=` back to its assignment. If it comes from
  an argument, read the callers. If the callers differ, record the worst case and
  list the callers in `evidence`.
- For `verdict: matches_constructor`, open the named constructor in
  `backend/app/services/access.py` and compare field by field. Similar is not
  enough.
- For `verdict: intentional_difference`, cite the comment, docstring, test or doc
  that explains the difference. If nothing explains it, the verdict is
  `suspicious` or `unclear`, not intentional.

**`rule_hits` and `rules`**
- One `rule_hits` entry per hit, but one `rules` entry per **rule**. Several hits
  in one function usually form one rule. Create the rule entry first, then point
  the hits to it.
- Before you write `duplicates_require`, find the route and its `require(...)`, and
  name the route in `note`.
- `monotonic: false` is the important flag. Ask: "Is there a condition that
  refuses even an owner or an app admin?" A refusal of every non-member, key,
  impersonated session or missing subject counts. If yes, write the
  `forbid_condition` in one sentence. If more authority only ever adds access,
  it is `true`.
- Hits in `backend/app/services/access.py` and `backend/app/core/permissions.py`
  are `core`, except type-specific branches inside `resolve_access`. Record those
  as rules with `kind: resolve_access_branch`.

**`bugs`**
- Run the history commands in `searches.yaml → history`. Open each candidate and
  read its fix diff, not only the title.
- Record only authorization bugs. For `preventable_by`, name the first milestone
  whose result would have stopped it. Use `unknown` only when you cannot decide,
  and say why in `summary`.

**`matrices/<area>`**
- Check `existing_tests` first. A case that an existing test already pins still
  gets an entry; point to that test in `existing_tests`.
- Trace each `expected` value to the line that refuses or allows. Put that line in
  `evidence`.
- If you need a new actor, add it to `principals.yaml` with `fixture: null`.
- Leave `test: null`. Writing the test is a separate step, under the
  `backend-tests` skill.

## Findings

When something looks wrong:
1. Add an `F-###` entry to `findings.yaml` with `issue: pending`.
2. Point to it from the entry (`finding_ids`).
3. Set the entry's verdict or `pinned_as` to `suspicious`.

Do not file a GitHub issue. Do not change code.

## Report

Return exactly this to the agent or person who started you:

```text
file: <file>   area: <area>
entries added: <n> (IDs <first>–<last>)
validator: <no errors | n errors, listed below>
unclear / unknown: <IDs, one line each with what is missing>
findings proposed: <F-IDs, one line each with the summary>
not done: <hits left, and why>
```
