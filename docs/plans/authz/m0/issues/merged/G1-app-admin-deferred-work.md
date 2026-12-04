# Deferred work must run with the member role, never the app admin flag

## Proposed metadata

- Labels: `bug`, `security`, `severity:medium`, `effort:m` (F-107's set; F-631 proposed
  `severity:low`, F-646 `enhancement` - both absorbed here)
- Type: Bug
- Project: VstormOS (the drafts name it so; the board is titled AgenticOS, organization
  project 9 - confirm which name the board uses before filing)
- Status: Backlog
- Milestone: `W18 · Nov 30–Dec 4` if filed today, otherwise `W19 · Dec 7–11`
- Line numbers refer to `3da317803f`; `backend/` is identical to `ec18eab3cf`, the
  commit the M0 inventory pins.

## Problem

`is_app_admin` replaces a person's role with every permission at `Scope.ALL`
(`backend/app/core/permissions.py:747-748`). Many paths that rebuild a person's
authority for work that runs later - a queued API run, a workflow step, a table trigger,
a webhook fire, a transfer job, a telephone call, a run resumed after an approval -
read that flag from the user row and carry it into the work. So an app admin who is
only a Viewer in an organization gets every permission in it whenever their work runs
in the background, while the same work started through `job_context`, a routine fire
or a channel message runs with Viewer rights. Example: app admin U, a Viewer in
organization O, publishes a workflow whose step writes a Virtual Table row; the step
succeeds on every run, although U could not write that row from the console without
the bypass, and a Viewer who is not an app admin is refused. One phone-call case is
also a revocation gap (F-631): a telephone call keeps the flag it had when the call was
claimed, so revoking the flag mid-call has no effect until hang-up, against the comment
that promises otherwise.

## The rule

Maintainer decision, 2026-12-04 (`docs/plans/authz/AGENTICOS_AUTHZ_CENTRALIZATION_PLAN.md`,
§6 M2):

> A live surface (an HTTP request, or a socket re-checking on each message) re-resolves
> the authenticated principal from its own credential and carries what it holds,
> `is_app_admin` included, exactly as `get_auth_context` does.
>
> Work with no person acting at that moment (jobs, trigger and exposure fires, workflow
> steps, resumed runs, scheduled checks, telephone calls) re-reads the stored person's
> current membership and runs with their member role, never the app admin bypass. A
> request that would queue such work for a non-member app admin refuses at once rather
> than failing later.

Consequence for the fix: the flag is dropped **at each deferred caller**, not inside the
shared constructors. `member_context`, `decider_context` and `current_actor` are also
called on live paths (for example `approvals.py:645`, `mcp_app.py:176`,
`conversation_environment_stream.py:186`), and rule 1 says those keep the flag.

## Change list

All rows were checked against the code at `3da317803f`. "Deferred constructor" below
means one new function next to `member_context` in `backend/app/services/access.py`
that does the same reads (`member_repo.get_active`, active user) and builds the
context **without** `is_app_admin`; the name is for the implementer (for example
`stored_member_context`). Inline `AuthContext(...)` sites can drop the keyword or call
that function.

### A. Behaviour changes

| # | `file:line` | Symbol | Today | Change to | Why |
|---|---|---|---|---|---|
| 1 | `backend/app/services/access.py:333-352` | `member_context` | Builds role + `is_app_admin=user.is_app_admin` (:351); ~45 callers, live and deferred | Leave its behaviour unchanged; add the deferred constructor beside it; state in both docstrings which kind of caller each serves | Live callers (`approvals.py:645` `_may_remember`, `artifact.py:1441` `_served_to`, …) must keep the flag under rule 1; dropping it here changes them too (verifier point on CS-003, accepted in principle, pending maintainer sign-off) |
| 2 | `backend/app/services/api_runs.py:290-295` | `ApiRunService._context` (session branch) | `is_app_admin=user.is_app_admin` (:294) | No flag | Called only from the worker (`run`, :197) and the re-check (:265) for a queued API run. CS-008 |
| 3 | `backend/app/services/conversation_environment_policy.py:101-112` | `current_actor` | Always copies the user-row flag (:111) | Take the flag decision from the caller (keyword or two functions); the live socket caller `conversation_environment_stream.py:186` keeps the flag, worker callers (rows 5-7) do not | Shared by a live socket and three worker paths. CS-021 |
| 4 | `backend/app/services/conversation_environment_policy.py:130` | `authority` | Calls `current_actor` again, re-reading the flag from the user row whatever the incoming `ctx` carried | Keep the incoming context's flag, narrowed by the current user row (`ctx.is_app_admin and user.is_app_admin`), so it can drop a revoked flag but never add one | Every worker path in rows 5-7 reaches `authority` (directly at `conversation_environments.py:405`, or through `live()` at :602); without this, rows 5-7 are undone |
| 5 | `backend/app/worker/tasks/conversation_environment_tasks.py:63` | environment inspection task | `current_actor(...)` with flag | Deferred form (no flag) | Worker job, no person acting. CS-021 |
| 6 | `backend/app/services/conversation_environment_browser.py:176` | `retain_tab` | `current_actor(...)` with flag | Deferred form | Rebuilt from the stored row's owner. CS-021 |
| 7 | `backend/app/services/conversation_environments.py:403` | `ConversationEnvironmentService.claim` | `current_actor(...)` with flag | Deferred form | Provisioning claim, called from `conversation_environment_runtime.py:645/702`, `sandbox_workspace.py:984`, `conversation_environment_project_files.py:55`, and `retain_tab`. CS-021 |
| 8 | `backend/app/services/follow_ups.py:167-171` | `FollowUpService.write` | Flag at :171 | No flag | Runs after commit (`spawn_after_commit`, :60) and from channel replies (`channels/next_steps.py:198`). CS-039 |
| 9 | `backend/app/services/virtual_tables/triggers.py:725-729` | `TableTriggerConsumer._fire_context` | Flag at :729 | No flag | A table trigger fire. CS-043 |
| 10 | `backend/app/services/workflow_execution/dispatcher.py:371-376` | `_principal_context` | Flag at :375; docstring :349-350 says the flag is kept | No flag; rewrite the docstring sentence | Every workflow step. CS-051 |
| 11 | `backend/app/services/workflow_execution/dispatcher.py:757-759` | `_script_action_call` (publisher re-check) | `member_context` for the version's publisher, flag included | Deferred constructor | A workflow step checking the publisher's standing; not in the M0 list (new) |
| 12 | `backend/app/services/workflow_execution/failure.py:81-85` | `start_error_workflow` | Flag at :85 | No flag | An error workflow started by a failed run. CS-052 |
| 13 | `backend/app/services/workflow_exposure.py:1821-1825` | `WorkflowExposureService._fire_context` | Flag at :1825 | No flag | Exposure fire admission (steps then go through row 10). CS-053 |
| 14 | `backend/app/services/project_workspace_transfer.py:194-198` | `ProjectWorkspaceTransferService.context` (session branch) | Flag at :198 | No flag | Called only from the job (`run` :204, :323). CS-062 |
| 15 | `backend/app/services/portability/transfers.py:360-364` | `PortableTransferService.context` (session branch) | Flag at :364 | No flag | Called only from `claim` :382, `run` :396, `_fence` :490. CS-066 |
| 16 | `backend/app/services/telephony/runtime.py:63` | `live_contact` | `acting_member` → `member_context`, flag included | Deferred constructor | All four callers (:155, :460, :589, :665) are telephone call handling; the result becomes `VoiceCaller.ctx` (:694-708). CS-049 / F-631 |
| 17 | `backend/app/services/voice/session.py:152-178` | `still_allowed` | :154 copies `caller.ctx.is_app_admin`; only a session token (:155-165) re-reads it; a telephone caller has `auth_token=None` (`telephony/runtime.py:700`), so the claim-time flag stays until hang-up | When `caller.phone_call_id is not None`, `is_app_admin=False`; reword the comment at :152-153 to say which callers it applies to | Telephone calls are named in rule 2; fixes the false promise in the comment. Web voice with a session token stays live and keeps the token re-read. F-631 |
| 18 | `backend/app/services/channels/continuation.py:136` | `_attempt` | `decider_context(...)`: flag included, and a non-member app admin is accepted with role `""` | A deferred form of `decider_context`: member role, no flag, `None` for a non-member (refused as `decider_unavailable`, :148-149). Update `decider_context`'s docstring (`access.py:358-366`) to say it serves live re-checks | A run resumed after an approval, queued by `parked_runs.py:138` with `spawn_after_commit`. CS-004; verifier point accepted in principle, pending maintainer sign-off |
| 19 | `backend/app/services/task_execution.py:330, 342, 362, 448, 467, 520, 538` | `wake`, `finished`, `settled` | `member_context` with flag | Deferred constructor | Task wake and routine-finished handling run in jobs, not in a request. Not in the M0 list (new) |
| 20 | `backend/app/services/routine_authority.py:434` | `RoutineAuthority._trigger_in` | `member_context`, then `execution_allows(db, ctx, …)` | Deferred constructor | A routine fire's admission. Not in the M0 list (new) |
| 21 | `backend/app/services/routine_delivery.py:253` | `publish_for_run` | `member_context`, then `owner.has(Perm.TABLES_CREATE)` and a task write as the owner | Deferred constructor | Post-run delivery writes as the routine owner. Not in the M0 list (new) |
| 22 | `backend/app/services/memory/extraction.py:404, 494` | `extract` | `member_context` | Deferred constructor | Post-run memory extraction. :494 only tests for `None`, so no visible change there; switch for consistency. Not in the M0 list (new) |
| 23 | `backend/app/services/credential_revocation.py:306, 323` | `_replace_secret`, `_replace_workflow_secret` | `member_context`, then `rotate_secret` as the routine creator / exposure principal | Deferred constructor (a creator who can no longer rotate gets the routine paused, as already happens at :318) | System work acting as another person. Not in the M0 list (new) |
| 24 | `backend/app/services/access.py:381-399` and its run-tool callers | `acting_member` | `member_context` with the user-row flag, whatever started the run. Callers: `agents/platform_approval.py:31`, `agents/platform_describers.py:158`, `agents/capabilities/background_tasks/_toolset.py:64, 92, 114`, `agents/capabilities/phone_calls/_toolset.py:48, 126`, `agents/capabilities/workflows/_toolset.py:136`, `services/conversation_tasks.py:261`, `services/memory/_runtime.py:167`, `services/runtime_tool_approvals.py:48`, `services/agent_runner.py:3464`, `services/run_project_workspace.py:98` | **Decision needed** (open question 1). Proposal: `AgentDeps` carries the run's own flag (true only for a run started on a live surface by an app admin), and `acting_member` ANDs it with the current user row | `AgentDeps` (`agents/deps.py:69`) carries no flag and no origin, so a tool called in a routine, trigger, channel or queued API run re-adds the flag that rows 2, 9, 13 removed from the run's context. Rows 2 and 9-13 are incomplete without this. Also resolves F-209 and F-210 |
| 25 | `backend/app/services/api_key.py:464-481`, used by `api_key.py:520` (`job_context`), `api_runs.py:280`, `dispatcher.py:377-381`, `project_workspace_transfer.py:182`, `portability/transfers.py:348` | `context_for_key` on deferred paths | Key branch keeps `is_app_admin` when the issuer is an app admin and the key is an OAuth (MCP) key granted the deployment-admin scope | **Decision needed** (open question 2): either drop the flag on these deferred key branches or document the exception | Rule 2 names no credential exception; `job_context`'s key branch carries the flag today, so it is not flag-free as F-646 states |
| 26 | `backend/app/services/parked_runs.py:127-149` | approval decision queueing `continue_in_chat` | Queues the continuation for any decider, including a non-member app admin | **Decision needed** (open question 3): refuse at once, or record the decision without a chat continuation, when the decider is a non-member app admin | Rule 2's "refuses at once rather than failing later"; overlaps F-102 |

### B. Comment only (no behaviour change)

Each site already leaves the flag out, which the rule says is correct. Add one line
saying deferred work runs with the member role and never the app admin bypass,
pointing at `docs/permissions.md` (add the rule there in the same PR so the comment
can link to a published page).

| # | `file:line` | Symbol | Note |
|---|---|---|---|
| C1 | `backend/app/services/agent_runner.py:4021` | `AgentRunnerService._run_owner_context` | Resuming a run as its owner. CS-027 |
| C2 | `backend/app/services/eval_suite.py:2077` | `EvalSuiteService._person` | Scheduled eval check. CS-007 |
| C3 | `backend/app/services/channel_link.py:306` | `ChannelLinkService._as_member` | **Not deferred work**: called from the `/me` link listing, an HTTP request (`places`, :276). The comment must give the real reason - the listing shows what the person's chat account reaches, and channel messages run without the flag (C4) - or the maintainer decides this live surface carries the flag (open question 4). CS-032 |
| C4 | `backend/app/services/channels/mentions.py:813` | `ChannelAgentRouter._membership_context` | Linked chat sender. CS-044 |
| C5 | `backend/app/services/channels/prompts.py:155` | `linked_member` | Chat approval button. CS-045 |
| C6 | `backend/app/services/proactive/_nightly.py:468` | `NightlyLook.look` | Nightly look. CS-046 |
| C7 | `backend/app/services/proactive/_role_pack.py:32` | `install` | Role pack install. CS-056 |
| C8 | `backend/app/services/api_key.py:535` | `job_context` (session branch only) | The key branch above it (:520) is row 25, not a comment. CS-059 |

## What must not change

- **Live callers of `member_context` and `decider_context`.** For example
  `ApprovalService._may_remember` (`approvals.py:645`, a person deciding an approval),
  `mcp_app.py:176`, `mcp_connection.py:2224/2324` (OAuth callback), and the artifact
  readers in `artifact.py`. Rule 1: a request carries what its principal holds. This is
  why the fix is per caller and `member_context` keeps its behaviour (row 1).
- **`current_actor` for the live environment socket** (`conversation_environment_stream.py:186`),
  which re-authenticates the session on connect (rule 1).
- **Notification recipient checks**: CS-048 (`notification_delivery.py:232-236`) and
  CS-055 (`workflows/nodes/notification_send/_handler.py:123-128`), and the similar
  reader check in `improvement_pipeline.py:2772`. They decide what a recipient may
  see when the item reaches them, not the authority the work runs with; an app admin
  reading their inbox in the console would see it anyway. Leave them as they are and
  say so in a comment if the implementer touches them.
- **Web voice calls with a session token** (`voice/session.py:155-165`): a live socket
  that re-reads the flag from the token on every heartbeat.
- **Membership re-checks.** Every deferred site keeps refusing when the person is no
  longer an active member; only the flag goes.

## Tests to add or change

Unit layer (mocked repositories, `pytestmark = pytest.mark.anyio`):

- `test_workflow_execution_dispatcher.py`: invert
  `test_an_app_admin_who_is_a_member_keeps_that_authority` (:530) to
  `test_an_app_admin_member_runs_steps_with_their_member_role` (role `"member"`,
  `is_app_admin` false); keep `test_an_app_admin_removed_from_the_organization_is_refused`.
  Add one for the publisher re-check (row 11) in `test_workflow_script_calls.py`.
- `test_channel_continuation.py`: replace
  `test_a_decision_by_an_app_admin_outside_the_organization_continues_as_them` (:203)
  with `test_a_non_member_app_admin_decision_is_refused_as_decider_unavailable`; add
  `test_an_app_admin_member_decision_resumes_with_their_member_role`.
- `test_voice_session.py`: `test_a_telephone_caller_never_carries_the_app_admin_flag`
  (a caller with `phone_call_id` and `ctx.is_app_admin=True` → `still_allowed` returns
  `is_app_admin` false); keep the token re-read test near :443.
- `test_telephony.py`: `live_contact` for an app admin member returns a context without
  the flag.
- One test per inline site, in the nearest existing file:
  `test_api_runs.py` (row 2), `test_conversation_environment_policy.py` (rows 3-4,
  including "authority never adds a flag the incoming context lacks" and "the live
  socket keeps it"), `test_background_follow_ups.py` (row 8),
  `test_table_trigger_contracts.py` (row 9), `test_step_failure.py` (row 12),
  `test_workflow_exposure_contracts.py` (row 13), `test_project_workspace_transfer.py`
  (row 14), `test_portability_transfers.py` (row 15),
  `test_task_execution_boundaries.py` (row 19), `test_routine_delivery_worker.py`
  (row 21), `test_memory_extraction_context.py` (row 22). Several of these files mock
  the user with `is_app_admin=False`, so today they cannot see the bug; the new case
  sets it to `True` and asserts it is gone.
- `test_resource_access.py`: pin the contract - `member_context` still carries the flag
  (live), the deferred constructor never does, both refuse an inactive member.

Integration layer (real Postgres, `backend/tests/integration/`):

- `test_deferred_work_ignores_app_admin.py`, parametrized over the deferred origins
  (queued API run, workflow step, error workflow, exposure fire, table trigger,
  follow-up, both transfers): an app admin who is a Viewer is refused an action Viewer
  lacks (for example a table write); an app admin who is an Owner still succeeds.
  Nearest files: `integration/test_table_triggers.py`, `integration/test_workflow_exposures.py`,
  `integration/test_api_run_requests.py`, `integration/test_workflow_run_dispatch.py`.
- Add the cases to the M0 matrices (`docs/plans/authz/m0/matrices/workflows.yaml`,
  `routines.yaml`, `approvals.yaml`; all have `entries: []` today) so M1/M2 keep them.

## Structural follow-up

In M2 each deferred origin becomes one documented method of the M1 principal service
(`services/principals.py`) that cannot carry the flag, the inline constructions and the
comments in part B go away, and the `AuthContext(` grep-guard allowlist keeps new
deferred sites from bringing the flag back.

## Supersedes

- F-107 (primary): CS-003, CS-008, CS-021, CS-039, CS-043, CS-049, CS-051, CS-052,
  CS-053, CS-062, CS-066, plus CS-004 for the continuation path (pending sign-off).
- F-631: row 16-17. Do not file the F-631 draft separately.
- F-646: part B. Do not file the F-646 draft separately (the constructor-hygiene group
  may link to this issue instead).
- Related, not merged: F-209 and F-210 (resolved by row 24 if the proposal is taken),
  F-106 (the live-socket side of the same rule), F-102 (non-member app admin; row 26).

## Open questions for the maintainer

1. **Agent tool calls during a run (row 24).** Is a tool call in an interactive web chat
   run a live surface (keeps the flag) and the same tool in a routine, trigger, channel
   or queued run deferred (no flag)? If yes, the run needs to carry its own flag in
   `AgentDeps`; if every run's tool calls count as deferred, `acting_member` can drop
   the flag outright, which also changes interactive chat for app admins.
2. **Deployment-admin-scoped OAuth keys on deferred paths (row 25).** Should a job,
   workflow step or transfer started with such a key keep `is_app_admin`, or does
   rule 2 apply to keys as well?
3. **Non-member app admin deciding an approval in a chat (row 26).** Refuse the decision
   request, or accept it and refuse only the chat continuation?
4. **`/me` chat-link listing (C3).** It is a live HTTP request; should it carry the flag
   under rule 1, or keep mirroring what channel messages can reach?
5. **Environment provisioning (rows 5-7).** A web chat run's browser or desktop
   environment is provisioned in a worker; under this change it is admitted with the
   member role even when the run itself was a live app admin session. Confirm that is
   intended.
6. The verifier points on CS-003 and CS-004 are accepted in principle but still
   `resolved: false` in `findings.yaml`; sign off before filing.
