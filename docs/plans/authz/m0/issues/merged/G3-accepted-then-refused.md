> **Correction (2026-12-07), after the findings were verified:** F-102's evidence is now `coding_tasks.py:66`, `knowledge_gaps.py:1887` and `knowledge_gap_tasks.py:131` (the member case), and CS-061 is a source. Rows citing `coding_tasks.py:62` or `knowledge_gap_tasks.py:128` describe the non-member path, which cannot happen.

# Queued work admitted with the app admin bypass, then refused at run time

## Proposed fields

- Labels: `bug`, `severity:low`, `effort:m`
- Type: Bug
- Project: VstormOS (board: AgenticOS, organization project 9), Status: Backlog
- Milestone: `W18 · Nov 30–Dec 4`. If filed from Monday, use `W19 · Dec 7–11`.

Line numbers refer to `3da317803f`. Its `backend/` is identical to `ec18eab3cf`, the
commit the source drafts cite.

## Problem

A deployment app admin (`User.is_app_admin`) holds every permission on a request,
because `AuthContext.permissions` gives them `Scope.ALL` (`backend/app/core/permissions.py:747-748`).
Work the request queues or enables runs later under a context rebuilt from the
membership alone. That context has the member role and no `is_app_admin`, which is
correct under the 2026-12-04 decision. The request and the work therefore check
different authority. Example: user U is an app admin and has the Member role in
organization O. U turns on automatic channel participation for a Slack binding. The
request accepts it, because `ctx.has(CHANNELS_MANAGE)` is true for an app admin. U is
stored as the execution account. Every later analysis rebuilds U as a Member,
re-checks `channels:manage` and refuses with "The execution account can no longer
manage channels". The binding still shows participation as on. The same thing
happens for every request that stores its starter and later rebuilds that starter
with `job_context`, for example an eval run started by an app admin whose role cannot
run the agent. The run is accepted, then fails with "Whoever started this eval may no longer run its agent or its dataset". For an app admin
who is not a member, the drafts' main scenario cannot be reached through the console
today (see Open questions). The fix below covers that case too, because a
membership-only context with role `""` holds nothing.

## The rule being enforced

Maintainer decision, recorded in
`docs/plans/authz/AGENTICOS_AUTHZ_CENTRALIZATION_PLAN.md` § M2 (2026-12-04):

- Work with no person acting at that moment re-reads the stored person's current
  membership. It runs with their member role and never with the app admin bypass.
- A request that would queue such work for a non-member app admin refuses at once,
  so the failure does not come later.

This issue applies the second point the only way that also covers the first point. A
request that queues or enables deferred work admits it with the authority the work
will have: the same context without `is_app_admin`. A refusal then happens on the
request, with a clear message, and the job never fails for that reason. This applies
to non-members and to members whose role lacks the permission.

## Change list

### Shared helper

| `file:line` | symbol | today | change to | why |
|---|---|---|---|---|
| `backend/app/services/access.py:332` (beside `member_context`) | new `deferred_authority(ctx)` | no helper; each queueing service checks the request `ctx`, which includes `is_app_admin` | return `dataclasses.replace(ctx, is_app_admin=False)`; keep `key_scopes`, `role`, `user_id`. Optionally raise `AuthorizationError("Join the organization to start work in it")` when `ctx.is_app_admin and not ctx.role` | One place states "queued work is admitted as the member it will run as". With role `""`, `ROLE_PERMS.get("")` is empty, so a non-member app admin is refused without a special case |

### Request side: entry points that queue work later rebuilt by `job_context`

Each row: admit the queued work with `deferred_authority(ctx)` (permission checks,
`resolve_access`, `get_runnable_spec` and the other admission reads). Keep the
request `ctx` only for what the request does now. The matching worker rebuild is given
so a reviewer can confirm both sides check the same thing.

| `file:line` | symbol | today | change to | why (worker that refuses) |
|---|---|---|---|---|
| `backend/app/services/coding_task_changes.py:136` | `CodingTaskChangeService.revert` | `get`, `get_conversation` and `recorded_for_task` checked with request `ctx`; enqueues `RevertCodingTask` at :202 | run those checks with `deferred_authority(ctx)` | `worker/tasks/coding_tasks.py:56-64` rebuilds with `job_context` and raises "The revert requester is no longer an active member" on `None` |
| `backend/app/services/api_runs.py:92` | `ApiRunService.queue` | `get_runnable_spec(ctx, ...)` at :121 and `for_api_run(ctx, ...)` with request `ctx`; enqueues `RunAgent` at :159 | admit with `deferred_authority(ctx)` | `ApiRunService._context` (:278-294) requires `get_active` and raises "can no longer run it". It still copies `is_app_admin` today (F-107); once F-107 lands it has the member role only |
| `backend/app/services/eval_run.py:1888` | `EvalRunService.start` (`plan`) | plans and authorizes with request `ctx`; enqueues `RunEval` at :2062 | plan/authorize with `deferred_authority(ctx)` | `eval_run_worker.py:412`, `:581`, `:917`, `:1353` rebuild with `job_context`; `_may_still_run` (:444) re-checks the agent and dataset, then fails the run with `_NO_LONGER_RUNS` / `_STARTER_GONE` |
| `backend/app/services/case_generation/facade.py:241` | `CaseGenerationService.start` | request `ctx`; enqueues `GenerateCases` at :301 | `deferred_authority(ctx)` | `case_generation/worker.py:43-50` (`requester`) → `REQUESTER_GONE` |
| `backend/app/services/case_key_draft.py:77` | `CaseKeyDraftService.start` | request `ctx`; enqueues `ExtractCaseKeys` at :116 | `deferred_authority(ctx)` | `case_key_draft.py:178` → `REQUESTER_GONE` |
| `backend/app/services/key_coverage.py:190` | `KeyCoverageService.start` | request `ctx`; enqueues `ReportKeyCoverage` at :235 | `deferred_authority(ctx)` | `key_coverage.py:314` → `REQUESTER_GONE` |
| `backend/app/services/authoring.py:690` and `:501` | `AuthoringService._start` (via `start_agent` :620, `start_skill` :661, `start_context` :675) and `start_for_skill_session` | request `ctx`; enqueues `RunAuthoring` at :768 / :530 | `deferred_authority(ctx)` in `_start` and `start_for_skill_session` | `authoring_worker.py:1707` → "Whoever started this is no longer a member." (`not_a_member`) |
| `backend/app/services/knowledge_gaps.py:1061` | `KnowledgeGapService.request_draft` | request `ctx`; enqueues `DraftTopic` at :1097 | `deferred_authority(ctx)` | `worker/tasks/knowledge_gap_tasks.py:169-176` returns `False` on `None`: the draft just ends as failed, with no reason given |
| `backend/app/services/knowledge_gaps.py:1699` | `KnowledgeGapService.classify` | `_require_runs_view(ctx)` and `_knowledge_base(ctx, edit=True)` with request `ctx`; enqueues `ClassifyGaps` at :1734 | `deferred_authority(ctx)` | `knowledge_gap_tasks.py:124-128` rebuilds with `KnowledgeGapService.acting_as` (`get_active`, no flag) and **silently** `break`s on `None` |
| `backend/app/services/improvement_pipeline.py:762` | `ImprovementPipelineService.start` | request `ctx`; queues `AdvanceImprovement` through `_queue` at :840 | `deferred_authority(ctx)` | `improvement_pipeline.py:2496` returns silently; `:2882` stops the session with `StopReason.PERMISSION`; `knowledge_gap_tasks.py:212` raises "The improvement requester is no longer a member" |
| `backend/app/services/improvement_pipeline.py:1729` | `_require_may_continue` (used by `retry` :1825, `continue_run` :2166 and 6 other callers) | checks request `ctx`; `_take_over` (:1736) then makes the caller the session's actor | check `deferred_authority(ctx)` here: this is the single point every continuation passes through | `_acting_as` (:1722) makes later steps run as this caller through `job_context` |
| `backend/app/services/skill_improvement.py:468`, `:561`, `:923`, `:1231`, `:1344` | `start`, `start_merge`, `continue_run`, `recheck`, `retry` | request `ctx`; record the caller as `actor_user_id` (e.g. :982, :1286, :1370) and queue `AdvanceSkillImprovement` (:3024) | `deferred_authority(ctx)` in each (or in the shared `_estimate`/`_require_helper` path if it covers all five) | `skill_improvement.py:1644` → `StopReason.PERMISSION` |
| `backend/app/services/skill_check.py:863`, `:839` | `SkillCheckService.start`, `start_update` (→ `_start` :903, which stores `created_by_user_id` at :992) | request `ctx` | `deferred_authority(ctx)` in `_start` | `skill_check.py:1113` (`advance`), `:1495`: the check stops and its agents are left unknown or skipped |

### Request side: configuration that stores an execution account (F-206)

| `file:line` | symbol | today | change to | why |
|---|---|---|---|---|
| `backend/app/services/channels/observation.py:78-86` | `validate_configuration` | `ctx.has(Perm.CHANNELS_MANAGE)` on the request `ctx`, true for any app admin; `get_runnable_spec(ctx, ...)` at :95 also with request `ctx` | check `channels:manage` and `get_runnable_spec` against `deferred_authority(ctx)`, the authority `_authority` will rebuild for `observation_user_id = ctx.user_id` | `_authority` (:236-247) requires `get_active` (refuses at :244, "The bot or its execution account is no longer available") and then `publisher_context` + `channels:manage` (refuses at :246-247) |
| `backend/app/services/agent_exposure.py:414-416` | `AgentExposureService.update` | calls `validate_configuration(self.db, ctx, ...)`, stores `observation_user_id = ctx.user_id` | no change if the helper is applied inside `validate_configuration`. Listed so the reviewer checks that the stored account and the validated account are the same person | the stored account is the one the analysis runs as |

### Worker side

| `file:line` | symbol | today | change to | why |
|---|---|---|---|---|
| `backend/app/services/api_key.py:495-540` | `job_context` docstring | says `None` when "no longer an active member"; says nothing about `is_app_admin` | state that the context never carries `is_app_admin` and is `None` for a non-member, app admin or not, by the M2 rule, and that queueing services admit with `deferred_authority` for this reason. Coordinate with the F-646 comment at the same site | so nobody "fixes" the asymmetry by adding the flag here |

## What must NOT change, and why

- **The worker-side rebuilds** (`job_context`, `KnowledgeGapService.acting_as`,
  `publisher_context`, `observation._authority`). They follow the rule. Adding
  `is_app_admin` back, or accepting a non-member, is the opposite of the decision.
- **`get_auth_context` (`deps.py:1536`) and `get_path_org_context` (`deps.py:1588`)
  and their `is_app_admin`.** A live request carries what the principal holds. Live
  work an app admin does on the request (reading, editing, the `/orgs/{org_id}/...`
  administration routes for members, groups, retention and invitations) keeps the
  bypass. Only the admission of *queued* work uses the member-role context.
- **Live browse (`backend/app/services/live_browse.py:390-394`).** It already copies
  `is_app_admin` (:399) for a member, as the live-surface rule asks. It refuses a
  non-member, and that matches every other socket: `get_active_organization_ws`
  (`deps.py:2280`, membership read at :2318) and the web chat handshake also require
  a membership. A non-member app admin cannot start the run whose browse they would
  watch. At most, add a one-line comment there. Do not widen it.
- **Key-started work.** `job_context` uses `context_for_key` for a key on both sides
  already. `deferred_authority` keeps `key_scopes`, so a key's narrowing is unchanged.
- **Work started for someone else** (`InstallRolePack`, `WelcomeMember` from
  `proactive/facade.py:228`, `:244`). It runs as the target member, not as the
  requesting admin. Out of scope.

## Tests to add

- Unit, `deferred_authority`: drops `is_app_admin`; keeps role, user, organization and
  `key_scopes`. A non-member app admin context (`role=""`) holds no permission.
- Service or API, one per family above (eval run, case generation, authoring, coding
  revert, improvement start and continue, skill improvement, skill check, knowledge gap
  draft and classify, API run queue): an app admin whose role is Viewer, or a role that
  lacks the permission, is refused **on the request** (403, nothing enqueued, no row
  written). An app admin who is an Admin or Owner is accepted, and the job runs.
- Observation: app admin with the Member role → `validate_configuration` refused.
  App admin with the Admin role → accepted, and one `analyze` passes `_authority`.
- Regression: a plain member's flows are unchanged. An existing
  `test_*_no_longer_member` worker test still passes, because the worker side still
  refuses a member who left after the request.
- Guard (optional, M2): a grep test that each `enqueue(` caller of the job kinds above
  sits behind `deferred_authority`. Alternatively, a matrix case in
  `docs/plans/authz/m0/`.

## Structural follow-up

In M2 the principal service (`services/principals.py`) should provide both "the
request's principal" and "the principal this request's deferred work will run as".
Queueing services then take the second one by type and do not rebuild it. With this
contract, it is no longer possible to admit with one authority and run with another.

## Supersedes

F-102 (CS-007, CS-022) and F-206 (R-034, R-035). F-204 (routine standing consent
accepted, then ignored) has the same pattern. It is tracked in group 5 / #3433 and is
not merged here.

## Open questions

1. **Reachability of the non-member case.** `get_auth_context` takes `ActiveOrg`.
   With `X-Organization-Id`, `get_active_organization` (`deps.py:885-891`) reads
   `member_repo.get_with_organization` and returns 404 for anyone without a membership,
   app admins included. Without the header, `fallback_for`
   (`services/organization.py:411`) returns only an organization the user belongs to
   (a personal organization's creator cannot be removed or replaced). So the
   `membership is None and user.is_app_admin` branch at `deps.py:1536` looks
   unreachable, and the F-102 reproduction (2xx with `X-Organization-Id: O`) would
   get 404. The only routes that accept a non-member app admin are the path-org routes
   (`members`, `groups`, `invitations`, `organizations`, `directory_mappings`). None of
   them was found to queue starter-bound work. Should the dead branch at :1536 be
   removed, or kept with a comment? That is a separate decision, so it is not in this
   change list.
2. **Other deferred paths with a stored person, not enumerated row by row.** These
   rebuild with `get_active` and will refuse a non-member. Once F-107 removes
   `is_app_admin` from them, they will also refuse a member app admin whose role is too
   weak. Their enabling requests need the same treatment:
   - workflow runs: `workflow_execution/facade.py:597` (`_admit`, stores
     `execution_principal_user_id` at :708), rebuilt by `dispatcher._principal_context`
     (:362-375)
   - workflow exposures: `workflow_exposure.py` `switch_on_*` at :328, :388, :436,
     :469, :515, :630, :673, rebuilt at :1808-1826
   - table triggers: `virtual_tables/triggers.py:156` `switch_on`, rebuilt at :708-729
   - the error workflow run-as: `workflow_registry.py:1180`, rebuilt by
     `workflow_execution/failure.py:77`
   - eval suites: `eval_suite.py:660` `create` / `:706` `update` store `owner_user_id`;
     `_person` (:2065) already drops the flag, and the suite is paused with
     `owner_inactive`
   - project workspace and portability transfers: `ProjectWorkspaceTransferService.context`,
     `PortableTransferService.context`

   Decide whether to include them in this issue or to do them with F-107. Routine and
   trigger creation (`agent_trigger.py:935`, `_creator_context` :3845) belongs to
   #3433.
3. **Exhaustiveness.** The list comes from searching for `job_context(` and
   `publisher_context(` callers and the M0 construction-site inventory. Other job kinds
   that rebuild a starter with a private `get_active` read could exist and were not
   found.
4. **Which message to show.** For a member with a weak role, "Insufficient permissions"
   is accurate. For a non-member app admin, should the message name the reason ("Join
   the organization to start work in it")? This only matters if question 1 finds a
   reachable path.
