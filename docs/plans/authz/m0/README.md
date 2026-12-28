# M0 authorization inventory

This directory holds the M0 inventory and the plan for the characterization tests,
from `../AGENTICOS_AUTHZ_CENTRALIZATION_PLAN.md` §6. It is the contract for every
person or agent that fills or checks these files. Read all of it before you edit
an entry.

M0 changes no production code. If an entry shows a bug, record a finding (F-###).
Do not fix the bug here.

## Files

| File | ID | One entry is | Complete when |
|---|---|---|---|
| `searches.yaml` | `S-##`, `H-##` | a search that defines what "complete" means, and the path-to-area map | (input, not filled) |
| `construction_sites.yaml` | `CS-###` | one line that matches search S-01 (`AuthContext(`) | every S-01 hit has exactly one entry |
| `rules.yaml` | `R-###` | one authorization **rule** outside `resolve_access`'s default `max(scope, grant)`. One rule can span several lines. | every rule that a `rule_hits.yaml` entry names exists |
| `rule_hits.yaml` | (none) | one line that matches a rule search (S-10 to S-15), with its disposition | every hit of S-10 to S-15 has exactly one entry |
| `bugs.yaml` | `B-###` | one past authorization bug (issue, PR or commit) | the history searches H-## have been read through |
| `findings.yaml` | `F-###` | one suspicious behaviour, to be filed as a GitHub issue | every `suspicious` verdict points to one |
| `principals.yaml` | `P-*` | one actor in the matrices (a role, a key, an impersonated session ...) | (input, extend as needed) |
| `matrices/<area>.yaml` | `M-<PREFIX>-###` | one characterization case: principal × resource × action → today's result | the area's flows are covered, each case has a test, and every M4/M5 rule and finding is pinned, tested or listed in `meta.not_pinned` |

`scripts/authz_inventory_check.py` checks the mechanical part of all of it (see
[Validation](#validation)).

`mutation_sweep/` holds the results of `scripts/authz_mutation_sweep.py`: one
mutation at a time applied to the principal constructors, and the matrix cases that
caught each one. The file named after a stage (`before-m1.json`) is the reference
the later stage is compared with; see [Mutation sweep](#mutation-sweep).

## The file header

Every YAML file starts with `meta`:

```yaml
meta:
  kind: construction_sites   # the schema this file follows; the validator rejects a mismatch
  schema_version: 1
  commit: ec18eab3cf         # the code that the line numbers refer to
  scope: "..."               # one sentence: what one entry is
  completeness_search: S-01  # optional: the search this file must cover
```

The line numbers refer to `meta.commit`. If the code moves, the validator reports
the anchor mismatch. Then re-pin the entries and update `commit`. Do not loosen
the check.

## Fields that every reviewed entry has

| Field | Rule |
|---|---|
| `id` | Unique in the whole inventory. Do not reuse or renumber an ID. If an entry is wrong, change it; if it is not needed, delete it and leave a gap. |
| `filled_by` | Who wrote the entry: `agent:<area>-filler`, or a GitHub login. |
| `status` | `draft` or `verified`. Only a verifier sets `verified`. |
| `verified_by` | Required for `verified`. It must be different from `filled_by`. |
| `evidence` | A list of `{ref: "path:line", shows: "..."}`. `path` is relative to the repository root. Every judgment field needs at least one ref that supports it. `shows` says what the line proves, in one sentence. |
| `disagreements` | A list of `{by, field, note, resolved}`. A verifier who disagrees adds one here. **Do not edit the filler's value.** An unresolved disagreement blocks `verified`. |
| `finding_ids` | IDs from `findings.yaml` |
| `existing_tests` | Test node IDs that already cover this entry, relative to the repository root (`backend/tests/test_x.py::test_y`), or `[]` |

A `location` is `{file, line, symbol, anchor}`:
- `file` and `line` are the line that matched the search.
- `symbol` is the enclosing `Class.method` or function.
- `anchor` is that line's text with the indentation removed, character for character.
  It lets a reader see the code without opening the file, and it lets the
  validator see drift.

`area` is not your choice. The validator calculates it from `searches.yaml →
areas`, where the first matching glob wins. Copy the value it reports. The area is
how the work is split between agents.

## `construction_sites.yaml`

| Field | Values | How to decide |
|---|---|---|
| `kind` | `construction`, `mention` | `mention` = the match is in a comment, a docstring or a string. A mention needs only `rationale`; all other judgment fields stay `null`. |
| `origin` | `request`, `agent_tool`, `trigger_fire`, `workflow_dispatch`, `public_surface`, `continuation`, `system`, `other` | Where the call is reached from. `request`: an HTTP/MCP request, the caller is signed in. `agent_tool`: during an agent run, for a tool. `trigger_fire`: a routine, trigger or watch fires. `workflow_dispatch`: a workflow node or run. `public_surface`: a widget, public link or channel message from someone who is not signed in. `continuation`: resuming work after a person's decision (approval, consent). `system`: no person: bootstrap, seed, cleanup job, `user_id=None`. Use `other` only with a rationale. |
| `subject` | `caller`, `run_person`, `creator`, `publisher`, `starter`, `decider`, `owner_literal`, `none`, `other` | Who `user_id` is. `owner_literal`: an owner chosen by code, e.g. the org's first owner in `bootstrap`. `none`: `user_id=None`. |
| `fields_set` | `AuthContext` field names | The keyword arguments in the call, literally. This is a fact. The validator reads the valid names from the dataclass. |
| `role_source` | `fresh_member_lookup`, `carried_from_ctx`, `stored_value`, `literal`, `unknown` | Where `role=` comes from. `fresh_member_lookup`: a member repository read (`member_repo.get_active`, `get`, ...) in the same call path, **at the time of the call**. Show it in `evidence`. `carried_from_ctx`: copied from another `AuthContext`. `stored_value`: from an attribute or row written earlier (e.g. `self.role`, a payload). `literal`: a constant (`OrgRoleName.OWNER`, `""`). |
| `membership_rechecked` | `yes`, `no`, `n/a`, `unknown` | Is a departed or deactivated member refused at this point? `yes` only with evidence (a `get_active` read, or an explicit check). `n/a` for `subject: none`. |
| `used_for` | list of `decision`, `attribution`, `audit`, `data_routing`, `tenant_only` | What the context built here is used for later. `data_routing`: it decides whose store data goes to (memory, personal KB). `tenant_only`: only `organization_id` is read. |
| `equivalent_constructor` | a name or `null` | The named constructor that would build the same context: a `PrincipalService` method (`PrincipalService.for_member`, `for_agent_tool`, `for_continuation`, `for_public_surface`, `from_request`, `for_workflow_dispatch`, `for_trigger_fire`, `for_job`), since M1 moved the old functions there. |
| `verdict` | `matches_constructor`, `intentional_difference`, `suspicious`, `unclear` | `matches_constructor`: same result as `equivalent_constructor`. `intentional_difference`: different, and a comment, docstring, test or doc says why. Cite it in evidence. `suspicious`: different, and nothing says why, or it can act with stale authority. This needs a finding. `unclear`: a draft only; it blocks `verified`. |
| `rationale` | text | One or two sentences. Required for every verdict. |

## `rules.yaml` and `rule_hits.yaml`

`rule_hits.yaml` is the complete, mechanical list. Each hit of S-10 to S-15 gets
one entry:

```yaml
- search: S-13
  file: backend/app/services/collection_access.py
  line: 84
  disposition: rule          # rule | duplicates_require | not_a_check | core
  rule_id: R-004             # required for `rule`, not allowed otherwise
  note: null                 # required for `not_a_check` and `core`
  filled_by: agent:knowledge-filler
  status: draft
```

| Disposition | Meaning |
|---|---|
| `rule` | Part of an authorization rule. Point to the `R-###` entry. Several hits can point to one rule. |
| `duplicates_require` | A `ctx.has(Perm.X)` that repeats the route's `require(Perm.X)` and adds nothing. Say which route in `note`. |
| `not_a_check` | The match decides no permission: a field definition, a schema field, attribution, or passing the value on. Say what it is in `note`. |
| `core` | Inside the central core (`backend/app/services/access.py`, `backend/app/core/permissions.py`) and covered by the core's own tests. |

`rules.yaml`, one entry per rule:

| Field | Values | How to decide |
|---|---|---|
| `name` | text | The function name if there is one (`writable_kb`, `may_approve`). Otherwise a short name such as `workflow_run_cancel`. |
| `location` | location | Where the rule is decided. If it spans several places, use the main one and list the rest in `evidence`. |
| `kind` | `resolve_access_branch`, `perm_check`, `scope_check`, `app_admin_check`, `ownership_compare`, `auth_fact_check`, `composite` | `resolve_access_branch`: a type-specific `if` inside `resolve_access`. `auth_fact_check`: depends on how the caller authenticated (session/key/impersonation). `composite`: more than one of these. |
| `resource` / `action` | text | The `ResourceType` key if there is one (`collection`, `agent`), otherwise a noun (`parked_call`, `membership`). The action is a verb (`write`, `approve`, `change_role`). |
| `inputs` | list of `role_perm`, `scope`, `grant`, `ownership`, `other_relation`, `credential_type`, `impersonation`, `resource_state`, `app_admin` | Everything the decision reads. `other_relation`: a relation other than owner (e.g. "the run's person"). |
| `monotonic` | `true` / `false` | `false` if any condition refuses even an owner or an app admin, so more authority (a higher role, a grant, app admin) cannot get past it. This includes refusing a non-member whatever their app admin flag, and refusing a key, an impersonated session or a missing subject whatever their role. Example: an owner cannot write into a member's personal KB. `true` if more authority only ever adds access. |
| `forbid_condition` | text | Required when `monotonic: false`: the condition that refuses whatever authority the caller has. |
| `on_refusal` | `authorization_error`, `not_found`, `tool_error`, `filtered_out`, `returns_false`, `conflict`, `invalid_input` | What the caller of the rule sees. `returns_false`: a bool or a result flag (such as a 200 with `ok: false`), and the caller decides what to do. `conflict`: a 409 (`AlreadyExistsError`). `invalid_input`: a 400 validation or field refusal (`BadRequestError`, `refused_field`). |
| `target_milestone` | `M4`, `M5`, `none` | `M4`: about a shareable resource (it has `owner_user_id`/`visibility`/grants). `M5`: about anything else (approvals, membership, keys, consent). `none`: stays where it is; give the reason in `description`. |
| `description` | text | The rule in one or two plain sentences. |

## `bugs.yaml`

| Field | Values |
|---|---|
| `ref` | `"#640"` (an issue or a PR), or `"commit:<sha>"` |
| `date` | `YYYY-MM-DD` or `null` |
| `title`, `summary` | What went wrong, for whom |
| `root_cause` | `scattered_rule`, `wrong_principal`, `missing_tenant_filter`, `ui_backend_mismatch`, `other` |
| `preventable_by` | `M1`, `M2`, `M3`, `M4`, `M5`, `none`, `unknown`. The first milestone whose result would have stopped this bug. `unknown` blocks `verified`. |
| `regression_test` | a test node ID or `null` |

Read every search under `searches.yaml → history`. Record only authorization bugs.
A bug that a search finds but that is not about authorization gets no entry.

## `findings.yaml`

| Field | Values |
|---|---|
| `summary` | What is wrong and who it affects |
| `source_ids` | The `CS-`, `R-` or `M-` entries that show it (at least one) |
| `severity` | `security` (wrong person can act or read), `correctness` (wrong author, audit, budget or store), `consistency` (same situation, different result elsewhere) |
| `issue` | A GitHub issue number, or `pending`. A person files the issue, not an agent. |
| `fix_policy` | Always `separate_pr` |

## `principals.yaml` and `matrices/`

`principals.yaml` defines each actor once. Its `fixture` is the pytest fixture that
creates it, or `null` until that fixture exists.

A matrix case:

| Field | Values | Rule |
|---|---|---|
| `id` | `M-<meta.prefix>-###` | The prefix is in the file's `meta.prefix`. |
| `principal` | a `P-*` ID | |
| `resource` | text | The row and its state, e.g. "personal KB owned by P-MEMBER". |
| `action` | text | |
| `entry_point` | `Class.method` | Always a **public service method** or route, never `resolve_access` directly. The cases must stay valid while M1–M5 change the internals. |
| `expected` | `allowed`, `authorization_error`, `not_found`, `principal_revoked`, `tool_error`, `filtered_out`, `invalid_input`, `conflict` | What the code does **today**. Find it out from the code; do not guess it from what seems right. `invalid_input`: a 400 (`BadRequestError`, `refused_field`). `conflict`: a 409 (`AlreadyExistsError`). `filtered_out` also covers a rule whose `on_refusal` is `returns_false`: an item, flag or stored permission left out of the answer while the call itself succeeds. The setup asserts what was left out, against a control where it is kept. |
| `source` | list | IDs (`R-004`, `CS-012`) or plan references (`"plan §4.2 row 3"`). At least one. |
| `pinned_as` | `current`, `suspicious` | `suspicious` needs `finding_ids`. The case still asserts today's behaviour. |
| `test` | node ID or `null` | `backend/tests/integration/test_authz_matrix_<area>.py::...`. The test file must contain the case ID: use it as the pytest ID. |

The test reads `principal` and `expected` from this file; it never repeats them.
A test module loads its matrix with `authz_matrix.load("<area>")` and registers
one setup per case with `@case("M-AGT-005")`. The setup builds the case's rows on
the `authz_world` fixture and asks the entry point. `authz_matrix.check` fails a
case whose setup acted as a different principal or got a different answer. A fix
that changes behaviour therefore changes `expected` here, and only here. Each run
ends with an "authorization matrix" table: every case, its expected answer, what
the code answered and how it is pinned.

A case expecting `invalid_input` or `conflict` names the refusal it expects: its
setup passes `refused_by=` to `outcome()`, the field or message text that
identifies the rule, so an unrelated validation error cannot pass as the refusal.

A matrix may leave a rule or finding unpinned in `meta.not_pinned`, a list of
`{id, reason}` with an `R-###` or `F-###` ID. Use it only when pinning needs a
model or the network, or when the rule has no allow/refuse answer to pin. The
`reason` is required. Only a matrix file may have it. An ID in `not_pinned` must
exist, and no case may cite it.

## Validation

Run from `backend/`, with the pinned interpreter:

```bash
uv run python3 ../scripts/authz_inventory_check.py                  # schema, references, anchors; coverage as progress
uv run python3 ../scripts/authz_inventory_check.py --area routines  # the same, coverage for one area only
uv run python3 ../scripts/authz_inventory_check.py --complete       # also: every search hit has an entry, every M4/M5 rule and finding is covered
uv run python3 ../scripts/authz_inventory_check.py --final          # also: everything verified, no pending issues, every case tested
```

The validator checks:
- each file against its schema: required fields, enum values, ID patterns, no unknown fields
- that IDs are unique and every cross-reference exists
- that each `location` line matches its search, and its `anchor` equals that line
- that each `evidence.ref` points to an existing line
- that each entry's `area` is the one calculated from its path
- that the direct classifier's route, admission, execution access check and worker
  batch entry points do not construct raw principals or read/set the admin bypass
  themselves (the separate improvement-session path is not part of this guard)
- the conditional rules: a `suspicious` verdict needs a finding, `monotonic: false`
  needs a `forbid_condition`, `verified` needs a different `verified_by`, no open
  disagreements, and no `unknown`/`unclear` values
- coverage of each completeness search, per area
- that a case's `test` file exists and contains the case ID
- matrix coverage over every rule with `target_milestone` M4 or M5 and every finding.
  An ID is covered when a case lists it in `source` or `finding_ids`, when the rule
  has `existing_tests`, or when a matrix lists it in `meta.not_pinned`. The run
  always prints the counts; with `--complete` each uncovered ID is an error. With
  `--area`, only the rules of that area are checked and findings are skipped.

It does not check whether a judgment is right. That is the verifier's job.

## Mutation sweep

The matrices protect a move only if every rule being moved is pinned by some case.
`scripts/authz_mutation_sweep.py` checks that: it breaks one rule at a time (18
mutations over the constructors M1 moves), runs every matrix test file against the
throwaway test database, and records which cases failed. Each mutation has a
`before` location (the code M0 pinned) and an `after` location (the same rule once
moved); a run per stage and `compare` show whether the moved code is caught by
exactly the same cases.

```bash
make docker-test-db
uv run --directory backend python ../scripts/authz_mutation_sweep.py check --stage before
uv run --directory backend python ../scripts/authz_mutation_sweep.py run --stage before \
    --out docs/plans/authz/m0/mutation_sweep/before-m1.json
uv run --directory backend python ../scripts/authz_mutation_sweep.py compare \
    docs/plans/authz/m0/mutation_sweep/before-m1.json docs/plans/authz/m0/mutation_sweep/after-m1.json
```

A result is `caught` (some case failed or errored), `survived` (every case passed)
or `broken` (an import or collection error, or fewer tests than the baseline: the
mutation tested nothing). The run refuses to start unless the unmutated suite
passes and the mutated files have no uncommitted changes. Two mutations survive by
design at M0, `agent_context.no_grants` and `_principal_context.stale`; the plan's
M1 section says why.

### M2: direct knowledge-gap classification

`scripts/authz_gap_mutation_sweep.py` runs only the two platform matrix cases and
the direct worker's post-enqueue authority tests. It starts with a green baseline,
then injects each fault in a fresh pytest process without writing application code:

- Give a job its starter's app-admin bypass. `M-PLT-073` and the demoted starter's
  real worker test must fail.
- Reuse a previous successful classification decision for the same starter and KB
  instead of rechecking at execution. The worker test that revokes the KB edit grant
  after admission must fail.

The runner rejects skips, setup/collection errors, different test selections and
missing expected catches. It records all observed failures in a new report. It
does not run, update or compare the historical 18 M1 mutations. After the F-102
fix both `M-PLT-072` and `M-PLT-073` refuse for insufficient scope; the job-admin
bypass mutation must break both, and skipping the worker recheck must still break
the revoked-grant case.

From the repository root, use a free port and a dedicated throwaway Compose project.
Run after any other DB suite has finished, on the code revision to be recorded:

```bash
export TEST_DB_PORT=55433
docker compose -p agenticos-authz-m2-test -f docker-compose.test.yml up -d --wait
POSTGRES_HOST=127.0.0.1 POSTGRES_PORT="$TEST_DB_PORT" POSTGRES_DB=authz_m2_test \
  POSTGRES_USER=postgres POSTGRES_PASSWORD=postgres \
  uv run --directory backend python ../scripts/authz_gap_mutation_sweep.py \
    --out docs/plans/authz/m0/mutation_sweep/after-m2-gap.json
docker compose -p agenticos-authz-m2-test -f docker-compose.test.yml down
```

For an extraction-stage run use a separate `extracted-m2-gap.json`. The fixture
creates and drops a PID-suffixed test database inside that project. Keep the two
stages separate; a report made with uncommitted inputs lists those changes.

### M4: live vs deferred credentials

`scripts/authz_m4_mutation_sweep.py` pins F-106 / F-107 / F-108 with a small
matrix selection and three pytest-only faults:

- Drop `is_app_admin` on the web-chat socket rebuild → `M-AGT-043` must fail.
- Restore the bypass on deferred member / workflow dispatch → `M-RUN-109` and
  `M-WF-031` must fail.
- Restore deployment-admin bypass on key rebuild / dispatch → `M-WF-064` must fail.

Controls that must stay green on the baseline: `M-AGT-042`, `M-RUN-108`,
`M-CHN-035`.

```bash
export TEST_DB_PORT=55434
docker compose -p agenticos-authz-m4-test -f docker-compose.test.yml up -d --wait
POSTGRES_HOST=127.0.0.1 POSTGRES_PORT="$TEST_DB_PORT" \
  uv run --directory backend python ../scripts/authz_m4_mutation_sweep.py \
    --out docs/plans/authz/m0/mutation_sweep/after-m4-live-deferred.json
docker compose -p agenticos-authz-m4-test -f docker-compose.test.yml down
```

## Workflow

Agents follow the `authz-inventory` skill (`.claude/skills/authz-inventory/`). It
holds the step-by-step procedure for each role and the report format. This
section is the summary.

### Filler (one agent per area)
Input: this README, one file, one area.
1. Run the validator with `--area <area>` to list the hits that have no entry.
2. For each hit, read the code, fill the fact fields, then the judgment fields, each
   with evidence.
3. Keep `status: draft`.
4. Run the validator until it reports no errors.

Do not touch entries of other areas.

### Verifier (a different agent, without the filler's context)
Input: this README and the entries.
1. For each entry, open every `evidence.ref` and work out each judgment field again
   from the code.
2. If you agree, set `status: verified` and `verified_by`.
3. If you disagree, add a `disagreements` item and leave the status.

Never change the filler's values.

### Maintainer
1. Settle the disagreements.
2. Review `findings.yaml` and file the issues.
3. Run `--final`.
