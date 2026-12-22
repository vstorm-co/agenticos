# Branches and what protects them

One long-lived branch.

```
feat/… fix/… ──pull request──▶ main
```

`main` is what a reader of this repository clones and what tags are cut from.
Everything reaching it does so as a squashed commit from a short-lived branch,
after CI has run on the pull request.

A push to `main` and a `v*` tag each also publish the two container images -
`ghcr.io/vstorm-co/agenticos-backend` and `-frontend`, `edge` and `sha-<short>`
from the branch, the version and `latest` from the tag - through
`.github/workflows/images.yml`. It has no pull-request trigger, so a fork cannot
publish under the organization's name, and it refuses a commit that is not on
`main`, so a tag pushed from a branch cannot move `latest` either;
[Deploy](deploy.md#the-images) says what pulls them.

There is no `dev`. There was, briefly: work landed there and reached `main` in
release pull requests. At this size it bought a staging branch nobody needed and
cost a second place for every change to sit, so it was removed.

## What is enforced, and by what

| Rule | Enforced by |
|---|---|
| No direct push to `main` | Ruleset — a pull request is required |
| CI green before merge | Required status checks: `lint`, `test`, `test-frontend`, `e2e`, `docs`, `Security Scan` |
| No new code-scanning alert merged | Code-scanning merge protection on the ruleset. **Not** the `analyze` jobs' own status, which is green whatever the analysis found — see [CodeQL](#codeql-runs-on-the-pull-request) below |
| Squash on merge | Ruleset — the only allowed merge method |
| Conversations resolved | Ruleset |
| Stale approvals dismissed on a new push | Ruleset |
| No force push, no deletion | Ruleset |
| No commit made while standing on `main` | `no-commit-to-branch` in `.pre-commit-config.yaml` |
| Spelling, across every tracked file | codespell — as a hook on the files a commit touches, and as `make lint-spelling` in CI's `lint` job over the whole tree |
| Routes hold only routers, no banner comments, no dead code | `check_routes.py`, `check_comments.py` and `vulture` — hooks in `.pre-commit-config.yaml` (each scans the whole tree, `pass_filenames: false`) and steps of `make lint-backend` in CI's `lint` job |
| No dependency declared that nothing imports | `deptry` — a step of `make lint-backend` in CI's `lint` job, gating on DEP002 and DEP004. Not a pre-commit hook: it reads the whole manifest against the whole tree, so there is no per-file version of the question |
| YAML formatting, workflow security, the pre-commit basics, across every tracked file | yamlfmt, zizmor and `pre-commit-hooks` (`end-of-file-fixer`, `trailing-whitespace`, `check-yaml/json/toml`, `detect-private-key` …) — as hooks on the files a commit touches, and as `make lint-precommit` in CI's `lint` job over the whole tree. Like spelling, these are per-file by nature, so a `rev:` bump that brings a new rule breaks every existing file with nothing noticing until an unrelated edit is refused by it |

A hook only ever reads what a commit touches, which makes it a poor gate on its
own: a misspelling that merges with its file sits there until somebody edits that
file for an unrelated reason, and their commit is refused by a word they did not
write. That is why the spelling check is in the table twice — the hook is the fast
feedback, `make lint-spelling` is what keeps the claim true for the tree.

The status checks are listed individually today. They should collapse into a
single aggregating `All Checks Passed` job, so that adding a CI job stops meaning
"remember to edit a ruleset" — a required-check list that drifts from the
workflow is how a build ends up passing on nothing.

### A required check may legitimately report `skipped`

!!! info "A `skipped` required check is a pass, not a problem"

    GitHub satisfies a required status check with `success`, `skipped` **or**
    `neutral`. So a backend-only branch gets no frontend answer at all - which
    means "green" on such a branch is a claim about fewer jobs than `make check`
    runs.

Three of those six do not run on every pull request. `test`, `test-frontend` and
`e2e` are 8.2, 5.3 and 5.1 billed minutes each, and a `changes` job decides which
of them a change set can provably not affect — `scripts/ci_changed_scope.py`, so
the rule is testable rather than a glob in a YAML file
([#317](https://github.com/vstorm-co/agenticos/issues/317)).

That is why the gate is a job-level `if:` and **not** a
`paths:` filter on the workflow: a filtered-out workflow never posts its checks at
all, so the ruleset waits for six contexts that will never arrive and the merge
button stays grey forever.

The classifier is written the timid way round: **a job is skipped only when every
changed path is provably irrelevant to it**, so an unrecognised path runs everything.

The permissive spelling of the same idea would let a new directory silently stop a
suite from running — which is not a red build but a green one with a gate missing
from it, and this repository has already paid for that twice (#143, #165).

Only two exemptions exist, both checked rather than assumed:

- `docs/**`, `mkdocs.yml` and a top-level `*.md`, because no test reads any of them;
- the opposite half of the tree, for each of the two unit suites.

`e2e` is exempted from neither half, and `lint` is never gated at all — because
`make lint-spelling` and `make lint-precommit` read every tracked file.

The second exemption stops short of one directory. `frontend/src/app/api/**` is
the BFF, and `backend/tests/api/test_bff_forwarded_paths.py` checks the
`/api/v1/…` paths those handlers hard-code against the backend's own route table
— so a change to a proxy runs the backend suite too. Skipping it there would be
the same green-with-a-gate-missing failure as above, on the one test written to
catch it.

Two details the timid direction needs in order to actually hold, both of which the
first version of this got wrong:

- Each gated job carries `!cancelled()` alongside the output check. Without it, a
  `changes` job that **failed** — a 502 from the API, a rate limit — would skip all
  three suites without their conditions ever being read, and since `changes` is not
  itself a required context, the merge button would go green over a branch where no
  suite ran.
- The job feeds `previous_filename` in as well as `filename`. A rename reports only
  the path it arrived at, so a module moved out of `backend/` would otherwise be one
  frontend path and skip the backend suite for a change that deleted a backend
  module.

What a change set skips is printed in the `changes` job's log. Locally nothing is
skipped: `make check` runs the whole set.

### A stacked pull request runs CI too

Two branches that edit the same file are told to stack — the second is opened
against the first rather than against `main` — so `ci.yml`'s `pull_request` trigger
carries **no `branches:` filter**. That filter matches on the *base*, and while it
was there a stacked pull request matched no trigger and ran nothing at all
([#359](https://github.com/vstorm-co/agenticos/issues/359)).

The dangerous half was not the missing run, it was how it read. A pull request with
no jobs shows an **empty** checks list, not a red one: `gh pr checks` answers "no
checks reported" and the rollup is empty, which looks like a run that has not started
yet. Four pull requests merged that way in one day, each verified only on a laptop.
Nothing closed the gap until the child was retargeted to `main` after its parent
merged, which is precisely when nobody waits for a fresh seven-minute run.

It costs little: the `changes` job classifies a stacked child on its own diff — it
reads `pulls/{n}/files`, which is the comparison against that pull request's own base
— and the concurrency group below cancels the child's superseded runs like any
other's.

That the trigger carries no base filter is asserted rather than assumed, in
`backend/tests/test_ci_workflow.py`. It has to be: a workflow that does not trigger
produces no evidence that it did not, so nothing about a run can reveal the
regression. The same file asserts the other property no run can show — that every
job bounds its own runtime, below.

One limit worth stating plainly: **a green stacked pull request was checked against
its parent, not against `main`** — checks belong to a head commit, so retargeting
carries the old result forward unchanged; that is inherent to stacking rather than
something a trigger can fix, and it is a reason to keep stacks short.

### CodeQL runs on the pull request

CodeQL used to be the second limit here. It ran from GitHub's default setup on a weekly
schedule, whose triggers were not in this repository, so a finding arrived on `main`
after the merge that introduced it. `.github/workflows/codeql.yml` replaces that
([#1415](https://github.com/vstorm-co/agenticos/issues/1415)): the analysis runs on
the pull request, on the same trigger as everything else here, and the weekly full
run is kept for the query packs that update between merges.

Two repository settings go with the workflow, and it can make neither. The first is
that default setup has to be switched off — GitHub refuses an advanced upload while
it is configured, so the two cannot coexist:

```bash
gh api -X DELETE repos/vstorm-co/agenticos/code-scanning/default-setup
```

The second is what actually refuses a merge. **A green `analyze` job means the
analysis ran, not that it found nothing**: `codeql-action/analyze` uploads its
results and exits 0 whatever is in them. Blocking the pull request is
[code scanning merge protection](https://docs.github.com/en/code-security/code-scanning/managing-code-scanning-alerts/about-code-scanning-alerts),
a rule on `main`'s ruleset beside the six required status checks, configured with a
tool and a severity threshold. Without it the alert is visible on the pull request
and in the Security tab, and nothing stops the merge — which is where this repository
was before, only slower.

### Every job bounds its own runtime

`changes` was the only job in `ci.yml` carrying a `timeout-minutes`, so the other
seven inherited GitHub's default of **360 minutes**
([#364](https://github.com/vstorm-co/agenticos/issues/364)), so a stalled job would
have held its required status check for six hours with nothing in this repository
ending it sooner. That was written as a precaution against something nobody had
seen. Fourteen `e2e` runs hit the bound in the four days to 18 August
([#879](https://github.com/vstorm-co/agenticos/issues/879)) — and what a job looks
like when it does is below.

| Job | Bound | Observed |
|---|---|---|
| `changes` | 5 | 7s |
| `lint` | 10 | 22s |
| `Security Scan` | 10 | 14s |
| `docs` | 15 | 4m34s |
| `test-frontend` | 45 | 20m07s |
| `backend-shards` | 45 | — |
| `test` | 10 | — |
| `e2e` | 25 | 8m01s |

Most observed times are from run 31116003994, a full matrix on `main`. The backend
time is from run 41102882122 and the frontend time from 41108431368, both on
30 October 2026. Image builds run separately in `images.yml`. Each bound is
several times its job rather than just above it: the timeout exists to end a stall,
and one tight enough to trim a legitimately cold cache is a red build for a reason
unrelated to the diff.

### One run per branch

`ci.yml` carries a concurrency group keyed on `github.ref`, so pushing again to a
branch cancels its previous run. That matters because `AGENTS.md` asks for a commit
and a push per finished piece: with nothing cancelling, 75 of the 369 runs in the
first six days of August were superseded while still in flight — about 1,800 billed
minutes answering questions about commits nobody was waiting on.

**A push to `main` is exempt, and the way it is exempted is the interesting part.**

The merge's own run is what makes the history and the badge mean anything, so a
`main` run must neither be cancelled nor queued.

`cancel-in-progress: false` gives only the first of those. `false` means *queue*, and
GitHub cancels any previously **pending** run in a group when a newer one is queued.

With a single group for `main` — merge A running, B pending — C landing would cancel
B outright, and B's commit would get no CI at all. At fourteen releases in six days
against a ~10 minute `main` run, two merges inside one window is not a rare shape.

So the group carries `github.run_id` on a push, which is unique per run: every
merge gets a group of its own and collides with nothing. Pull requests all resolve
to the same suffix and go on cancelling each other per `github.ref`.

### Two things report `cancelled`, and only one of them is that

The section above is the cancellation that is working as designed, and it is the
explanation everybody reaches for. **The other one is a job that ran out of its
`timeout-minutes`** — GitHub records a job it ended on the bound as `cancelled`,
not as a failure — and a `cancelled` required check is *not* treated as a pass the
way a `skipped` one is, so the merge stays blocked on a diff that is fine.

Telling them apart takes one look:

| | Superseded (#317) | Ended on its bound (#879) |
|---|---|---|
| What else is in the run | every in-flight job cancelled together | **one** job; the rest are green |
| The run's own conclusion | `cancelled` | `success`, less the one job |
| Duration of the cancelled job | whatever it had reached | its `timeout-minutes`, to the second |
| A newer push on the branch | yes — that is the cause | no |
| The log's last line | `The operation was canceled.` | the same line, which is the trap |

The duration is the tell. `gh api repos/vstorm-co/agenticos/actions/runs/<id>/attempts/<n>/jobs`
gives `started_at`, `completed_at` and per-step conclusions — **and it must be the
`attempts/<n>` form**, because a re-run rewrites what the plain `runs/<id>/jobs`
endpoint answers, so a job re-run into the green reports `success` there and the
original conclusion is gone.

What the fourteen had in common was one step: `playwright install --with-deps`
shelling out to `apt-get`, which stalls unbounded when the runner's Azure mirror is
unreachable. The e2e job no longer installs system packages at all, and
`backend/tests/test_ci_workflow.py` refuses a step that would. The general lesson
outlives that step, though: **a step reaching a third party is a step that can hang
without a bound of its own**, and one that does spends the job's whole budget and
then reports as somebody else's cancellation.

## Squash, and why the pull request title matters

!!! important "The pull request description *is* the commit message that survives"

    `main` keeps one commit per pull request, built from the title and body rather
    than from the branch's own commits. `AGENTS.md` has the format.

So `wip`, `fixup` and `try again` never reach it — and the description is not a
courtesy.

## The escape hatch

!!! warning "There are no bypass actors"

    An owner who needs to merge something now disables the ruleset, merges, and
    turns it back on - three clicks and an audit entry, which is the right amount
    of friction for something that should be rare.

That is deliberate: a bypass that is always available is a bypass that gets used
weekly, and a release path nobody can describe.

## Dependency updates

The backend runs weekly, with the agent frameworks grouped apart from everything
else — they move fast and this codebase is meant to track them. `fastmcp` and
`fastmcp-slim` are a group of their own: `fastmcp` holds no code and pins
`fastmcp-slim` to its own release, a pin the backend's uv override replaces, so
the two are proposed together, and `tests/test_fastmcp_override.py` fails if
they part. The frontend runs monthly, after a seven-day cooldown.

Dependabot proposes updates for **direct** dependencies. Everything under them
moves only when a direct one drags it along, which is why
`.github/workflows/dependency-freshness.yml` exists: once a week it upgrades the
entire lock — transitive packages included — runs the whole suite against it,
and opens an issue if that breaks. Nothing is committed; the upgrade is thrown
away with the runner. `make deps-upgrade-all` is the same thing locally, and is
how a red issue from it reproduces.

The agent frameworks get a narrower check of their own. `pydantic-ai-slim` pins
`pydantic-graph` exactly and `pydantic-ai-harness` pins slim exactly, so the three
move as one tuple, with `pydantic-ai-skills` riding on both, and the
`agent-frameworks` group holds all four. `.github/workflows/agent-frameworks.yml`
runs `make test-agent-frameworks` (Code Mode and its checkpoints, guardrails and
reviewers, Skills, nested delegation) on two legs: the tuple the lock pins, and
the newest one the rest of the lock allows. `pydantic-monty` stays at its pin on
both, because a Monty move has to account for paused Code Mode checkpoints.

It runs weekly and by hand, as `dependency-freshness.yml` does, and also on a pull request
or a push to `main` that changes `backend/pyproject.toml` or `backend/uv.lock`, a
Dependabot framework bump included. Changes to the Code Mode checkpoint adapter,
input guardrails or loop guard also run both checks.

The job summary names the tested tuple beside
the newest release, and a failure names it in its annotation. When the newest
release does not resolve, the `next` leg warns and the summary carries the
resolver's reason. To reproduce that leg, run `uv lock --upgrade-package` for the
four grouped packages and `uv sync --dev` in `backend/`, then
`make test-agent-frameworks`.

Two things about it are not obvious, and both cost time before they were
understood:

- **A group pattern must carry a trailing `*` to match a dependency written with
  extras.** `pydantic-ai-slim[openrouter,…]` is not matched by
  `pydantic-ai-slim`. That silence cost months: the `agent-frameworks` group
  never opened a single pull request, and the runtime rode in
  `backend-everything-else` with its majors. Conversely `fastapi` stays exact
  because it is declared without extras and needs no wildcard; it used to need
  to avoid one, since `fastapi*` also caught `fastapi-cache2`, until that
  dependency was removed in #155.
- **Dependabot cannot update `frontend/bun.lock`.** Its npm ecosystem knows
  `package-lock.json`, `yarn.lock` and `pnpm-lock.yaml`, and not bun's. So a
  frontend bump arrives as `package.json` alone and `bun install
  --frozen-lockfile` refuses the mismatch, turning `test-frontend` and `e2e` red
  for a reason unrelated to the dependency. **Regenerate it by hand** on the
  pull request branch:

  ```bash
  cd frontend && bun install --lockfile-only && git commit -am "build(deps): sync bun.lock"
  ```

  Automating that is harder than it looks: a workflow on `pull_request` gets a
  read-only token when Dependabot triggered it, whatever its `permissions` block
  says, so it cannot push the result back.

**Dependabot cannot read the backend while it requires Python 3.15.** Its uv
job stops at the `requires-python` line, so it opens no backend pull requests -
`make deps-upgrade` moves the lock by hand - and its alerts would keep matching
the versions locked before. `.github/workflows/dependency-graph.yml` therefore
submits the graph itself: on every push to `main` that moves `backend/uv.lock`,
`scripts/dependency_snapshot.py` lists each locked version, and alerts open and
close against those.

## Reviews

The [automated reviewer](code-review.md) runs on every pull request. It is never
a required check, so it cannot fail a build — but its findings are review
threads, and the ruleset above requires those resolved. Replying is not enough —
somebody has to mark the thread resolved before the merge button comes back. See
[code-review.md](code-review.md).

CodeQL's quality half opens threads on the same terms, as
`github-code-quality[bot]`. It cannot be filtered by rule or by path — the only
switch is off, for a whole language, which is not a trade worth making —
so [code-review.md](code-review.md#codeql-and-the-findings-that-block-a-merge)
lists the findings already adjudicated instead, and resolving one of those costs a
click rather than an essay.

## Recap

- **One long-lived branch.** Branch, pull request, squash on merge.
- A push cancels the run in flight, so pushing again is also a decision to stop
  caring about the previous answer.
- CI runs **fewer jobs than `make check`** — a skipped required check is a pass, not
  a problem.
- `main` is exempt from cancellation, and the way it is exempt is a concurrency
  group carrying `github.run_id` — unique per run, so no `main` run cancels another.

## Draft pull requests

Drafts run backend/frontend lint and dependency/security checks. Backend and
frontend test suites, the production build, E2E, the docs build and CodeQL wait
until **Ready for review**. That transition starts the checks without another
push. Subsequent pushes on a ready PR run the applicable checks as before.
Returning to draft cancels its superseded run and leaves the light checks active.
Use focused local tests while iterating; mark the PR ready when you need full CI.
A draft cannot merge. Ready PRs keep the existing required checks and code-scanning
protection; changing draft status does not waive them.

## Release cuts and release trains

The release cadence is the [maintainer decision in discussion #3208](https://github.com/vstorm-co/agenticos/discussions/3208#discussioncomment-19796269). A release per merged PR is not required.

Keep separate PRs and use one **manual daily release train** when there are
Unreleased changes. There is no scheduled cut or automatic publication. The team
workflow is:

1. During development, use drafts, focused local tests and light CI checks.
2. Mark the PR Ready for review to start the full applicable CI and CodeQL.
3. Merge each reviewed, green PR independently. Do not wait for the previous PR's release.
4. Once per day, prepare one cut containing all merged Unreleased changes. Use a minor bump for features or breaking changes and a patch for fixes only.
5. Before publishing, require successful CI and CodeQL for the cut merge SHA, including permitted checked-source reuse. Publish the release and tag together. Production deployment retains its separate approval.
6. Ship urgent hotfixes immediately through the same review, checks, cut and approval process, outside the daily cadence.

Stacked PRs merge in dependency order and may share the same release. Combining
unrelated changes into one large PR is unnecessary. Each ready PR and each source
merge still runs its applicable CI: batching releases reduces release overhead,
not the validation owed by an individual change.

Merge the feature PRs first, then prepare one cut for the train. Select the largest
bump shipped: `make release-cut BUMP=patch` or `BUMP=minor` prints a plan from fresh
`origin/main`. Add `CREATE_PR=1` to create a dedicated worktree, update only the
changelog and three application versions, commit, push and open the cut PR using
your `gh` login. It refuses empty Unreleased sections and concurrent open cuts.
It never merges or publishes. After the cut merges, create the release and its tag
together, targeting the cut merge commit, as described in `AGENTS.md`.

Both CI and CodeQL recognize cuts by their actual git trees. Only CHANGELOG and
application versions may differ; dependencies, configuration, file modes and all
other source must match a prior successful full run. CI requires all three heavy
suites to have succeeded, and CodeQL requires all four analyses. Skipped jobs are
not evidence. PR evidence records the synthetic merge SHA actually checked,
rather than trusting the run API’s branch-head SHA.

The last 30 successful runs are searched; missing evidence or API
failure runs full checks. This applies to the cut PR and its merge on `main`.
Ordinary source changes run the existing checks, and scheduled CodeQL stays full.
The ruleset and code-scanning merge protection remain enabled.

CodeQL reuse additionally requires all four retained SARIF reports from a full
analysis. It uploads them for the new commit and waits for processing, so code-scanning
merge protection still receives results for that commit. Reused runs do not seed
further reuse; scheduled analyses remain full.

Images still build backend and frontend for the cut SHA because those images
contain the application version. A tag reuses that SHA's published manifests;
scans and all six SBOMs still run, and SBOMs attach to the existing release. Each
missing image is built separately. Browser images can also reuse a manifest keyed
by their complete Docker context, pinned Debian base digest and ISO week: package
updates force a refresh on the first build of each week. SHA and version aliases
remain available for deployment and rollback.

Production deployment is offered when a stable release is published. Drafts and
prereleases do not offer it. The production approval, main ancestry check and
manual `workflow_dispatch` remain; explicitly select a commit or tag for rollback.
The queue watcher compares against the latest stable release, rather than unreleased
commits on main, and reports unknown lag after a manual deployment.
