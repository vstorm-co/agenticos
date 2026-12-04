# Build subject-less AuthContexts only with anonymous(); fix fallback docstring

## Proposed fields

- Type: Task
- Labels: `enhancement`, `effort:s`, `security`
- Project: VstormOS (board: AgenticOS, organization project 9), Status: Backlog
- Milestone: `W18 · Nov 30–Dec 4` if filed today; `W19 · Dec 7–11` if filed later
- No behaviour change. Line numbers are at worktree HEAD `3da317803f`. The backend is
  the same as at `ec18eab3cf`, the commit the source drafts used.

## Problem

`AuthContext.anonymous` (`backend/app/core/permissions.py:640`) says it is "the
single constructor" for a subject-less context, "so 'where can a subject-less context
come from' is a grep rather than an audit". Seven sites in `backend/app` bypass it
and build `AuthContext(user_id=None, ...)` by hand. Six of them use `role=""`. The
project copy cleanup worker uses `role="owner"`. So the grep misses all seven, and
the documented invariant is false.

The `"owner"` role does not leak through the permission API.
`AuthContext.permissions` (`permissions.py:745`) returns `{}` when `is_anonymous`,
so `has()`, `scope_for()` and `resolve_access` refuse it whatever the role string
says. But some code reads `ctx.role` directly, without that check:
`notification_center.py:1510` and `:1568` (`ctx.is_app_admin or ctx.role in
_ESCALATION_ROLES`, where the set holds `owner` and `admin`), `console_catalogs.py:41`,
`conversation.py:1035` (`not ctx.role`), `discord_role_mapping.py:88` and
`channel_bot.py:1093` (`assignable_roles(ctx.role)`). If the cleanup context ever
reached one of the notification gates, it would pass as an org admin. It does not
reach them today. `cleanup_project_copy`, `resolve_for_teardown` and the vault reads
under them read only `ctx.organization_id`. So there is no live defect, but nothing
pins this.

Separately, the `subject_is_publisher_fallback` docstring (`permissions.py:568-576`)
says the flag is "set in exactly two places", and the pin test it cites lists four.

## The rule

Maintainer decision (2026-12-04): **a subject-less context must be built with
`AuthContext.anonymous`, the single constructor for it.** Do not hand-build one, and
do not add a second constructor for system work. `docs/permissions.md#contexts-with-no-subject`
already states this rule, so the code catches up with the docs.

`anonymous(organization_id)` is enough for every site. Each site needs only an
organization, and none needs a role:

- The `"owner"` at `project_tasks.py:41` has no reader. The context goes only to
  `SandboxWorkspaceService.cleanup_project_copy` (`sandbox_workspace.py:2053`), then
  to `SandboxConnectionService.resolve_for_teardown` (`sandbox_connection.py:801`),
  then `_named`, `_unsealed` and `_validate_credential_host`, and then
  `OrganizationSecretService.resolve_for_bindings` and `open_for_address`. All of
  these read only `ctx.organization_id`.
- The six `role=""` sites end in the same teardown chain, through `_purge_remote`,
  `purge_for_conversation` or `discard_personal_coding`. `discard_personal_coding`
  also compares the row's organization with `ctx.organization_id`.

So the `anonymous()` signature needs no change. The role string changes from `""` or
`"owner"` to `"anonymous"`. That matters only to the direct `ctx.role` readers listed
above, and none of them is on these paths. See open question 2.

## Change list

| `file:line` | Symbol | Today | Change to | Why |
|---|---|---|---|---|
| `backend/app/worker/tasks/project_tasks.py:41` | `settle_project_copies` | `AuthContext(user_id=None, organization_id=payload.organization_id, role="owner")` | `AuthContext.anonymous(payload.organization_id)` | Hand-built subject-less context with the literal owner role, and nothing explains it (CS-014). Only `organization_id` is read downstream. Removing `"owner"` closes the direct-`ctx.role` exposure above. |
| `backend/app/services/sandbox_workspace.py:2108` | `SandboxWorkspaceService.purge_personal_coding` | `AuthContext(user_id=None, organization_id=row.organization_id, role="")` | `AuthContext.anonymous(row.organization_id)` | Hand-built subject-less context (CS-016). It is passed only to `_purge_remote`, then `resolve_for_teardown`. |
| `backend/app/services/sandbox_workspace.py:3343` | `retry_pending_destroys` | `AuthContext(user_id=None, organization_id=pending.organization_id, role="")` | `AuthContext.anonymous(pending.organization_id)` | Hand-built subject-less context (CS-017). It is passed only to `resolve_for_teardown`. |
| `backend/app/services/browser_profile.py:305` | `_purge` | `AuthContext(user_id=None, organization_id=payload.organization_id, role="")` | `AuthContext.anonymous(payload.organization_id)` | Hand-built subject-less context (CS-018). It is passed only to `resolve_for_teardown`. Change only the constructor; keep the exact-host check (see "What must not change" and open question 1). |
| `backend/app/services/conversation_environment_managed_browser.py:102` | `purge_ephemeral` | `AuthContext(user_id=None, organization_id=resource.organization_id, role="")` | `AuthContext.anonymous(resource.organization_id)` | Hand-built subject-less context (CS-020). It is passed only to `resolve_for_teardown`. Keep the comment at `:99-100` and the exact-host check (see open question 1). |
| `backend/app/services/retention.py:432` | `RetentionService._purge_batch` (`conversations`) | `AuthContext(user_id=None, organization_id=organization_id, role="")` | `AuthContext.anonymous(organization_id)` | Hand-built subject-less context (CS-067). `purge_for_conversation` reads only `organization_id`. |
| `backend/app/services/retention.py:455` | `RetentionService._purge_batch` (`workspaces`) | `AuthContext(user_id=None, organization_id=organization_id, role="")` | `AuthContext.anonymous(organization_id)` | Hand-built subject-less context (CS-068). `discard_personal_coding` compares only the organization. |
| `backend/app/core/permissions.py:640-648` | `AuthContext.anonymous` docstring | "A context for a visitor nobody can name." | Keep the signature. Widen the summary to: a context with no person behind it, either an anonymous visitor or organization-scoped system work (teardown, retention, destroy retries). It holds no permission either way. | After the change, five teardown and retention callers use it. The docstring must not read as visitor-only, or the next author will hand-build a context again. |
| `backend/app/core/permissions.py:568-576` | `AuthContext.subject_is_publisher_fallback` docstring | "Invariant: set in exactly two places" (`publisher_context`, `AgentTriggerService._creator_context`), and "pins both assignment sites" | Four setters, one line each: `publisher_context` (`services/access.py:452`), `_creator_context` (`services/agent_trigger.py:3878`; `_readiness` at `:683` repeats the same expression for a preview), `job_context` (`services/api_key.py:527`, `:539`; queued work is not the starter talking), and `EvalSuiteService._person` (`services/eval_suite.py:2081`; scheduled or triggered checks). Then: "`test_publisher_standing.py` pins the set." | The docstring disagrees with code and with the pin test (`backend/tests/integration/test_publisher_standing.py:140-163`). A reviewer who trusts it misses two stand-in constructors (F-105). |

The F-646 comments (the deferred rebuild sites that leave out `is_app_admin`) are
tracked in the app-admin-on-deferred-work issue. They can be done in the same PR.

## What must not change

- **Each teardown path stays subject-less and scoped to the organization.** Do not
  give these contexts a `user_id`, a role from `OrgRoleName`, or `is_app_admin`.
  Teardown must work after the requester has left (`project_tasks.py:31-32`), and the
  retention sweep runs as the organization's policy with no person behind it.
- **The exact-host checks after `resolve_for_teardown`** stay as they are:
  `browser_profile.py:311` and `conversation_environment_managed_browser.py:106`
  (connection kind, id, organization and `base_url` must match the stored values). The
  inventory judged these two sites `intentional_difference` because of these checks,
  and the comment at `conversation_environment_managed_browser.py:99-100`. This change
  touches only the constructor call.
- **Subject-bearing owner contexts are not part of this change.** They have a real
  `user_id` and a deliberate `OrgRoleName.OWNER`, and the inventory judged them
  `intentional_difference`: CS-011 `commands/bootstrap.py:128`, CS-012
  `commands/refresh_assistant.py:73`, CS-013 `commands/seed_skills.py:119`, CS-015
  `services/sandbox_connection.py:484`, CS-029 `services/assistant.py:511`, CS-033 and
  CS-034 `services/shipped_agents.py:115` and `:127`, CS-035 and CS-036
  `services/system_agents.py:164` and `:193`. The grep-pin test below must match only
  `user_id=None`, so it does not catch these.
- **`AuthContext.permissions` stays as it is**, with the `is_anonymous` check at
  `permissions.py:745` that runs before the role is read. So does `_NO_ROLE =
  "anonymous"` (`:521`).
- **Tests that hand-build subject-less contexts on purpose stay as they are**, for
  example `backend/tests/test_resource_access.py:390` (a subject-less owner admits
  nothing). The pin test scans `backend/app` only.
- **`test_publisher_standing.py`'s assertion stays as it is.** It already lists the
  four setter files. Only the production docstring is wrong.
- **No docs page change.** `docs/permissions.md:589-596` and its `.pl`, `.de` and
  `.es` translations already state the rule this change makes true.

## Tests to add

1. **Grep-pin test for subject-less construction.** Add it beside
   `test_only_publisher_context_sets_the_fallback_flag` in
   `backend/tests/integration/test_publisher_standing.py`, or in
   `backend/tests/test_permissions.py`, because it is a pure file scan. The test scans
   `backend/app/**/*.py` for `AuthContext(` calls whose arguments contain
   `user_id=None`, including multi-line calls. It asserts that the only match is
   `core/permissions.py` (the `cls(user_id=None, ...)` in `anonymous`). Match `cls(`
   and `AuthContext(` together, or allow `core/permissions.py` by name. The docstring
   says why: the invariant in `AuthContext.anonymous`, and that a new site must be
   argued for in a diff. Seven files fail this test today.
2. **Unit test in `backend/tests/test_permissions.py`.**
   `AuthContext.anonymous(org).permissions == {}`, `has(p)` is false for every `Perm`,
   `role == "anonymous"`, and `subject_id` raises `AuthorizationError`. No unit test
   pins `anonymous()` itself today. `test_resource_access.py:390` tests a hand-built
   context.
3. **Make the existing teardown tests stronger where they inspect the context.**
   `backend/tests/test_browser_profile.py:385` asserts only `user_id is None`. Assert
   `ctx.is_anonymous and ctx.role == "anonymous"` there, and add the same assertion in
   `test_conversation_environment_managed_browser.py` (`purge_ephemeral`),
   `test_sandbox_workspace.py` (`retry_pending_destroys`),
   `test_project_workspace_transfer.py` (`settle_project_copies`),
   `test_retention.py` (`_purge_batch`), and `test_subscription_accounts.py` or
   `test_services_organizations.py` (`purge_personal_coding`), wherever a
   `resolve_for_teardown` mock is already awaited. Then a revert to a hand-built
   context fails in a behavioural test, not only in the grep test.
4. Run the existing focused tests unchanged: `test_publisher_standing.py`,
   `test_sandbox_workspace.py`, `test_browser_profile.py`,
   `test_conversation_environment_managed_browser.py`,
   `test_project_workspace_transfer.py`, `test_retention.py` and
   `test_subscription_accounts.py`.

## Supersedes

- F-101 (`docs/plans/authz/m0/findings.yaml`; sources CS-014, CS-016, CS-017, CS-018,
  CS-020, CS-067, CS-068)
- F-105 (sources CS-007, CS-032)
- Not merged: F-646 (see the note under the change list).

## Open questions

1. **Do CS-018 and CS-020 count?** `findings.yaml` F-101 lists both in `source_ids`,
   and the "seven sites" count includes them. But their `construction_sites.yaml`
   entries say `verdict: intentional_difference` and have no `finding_ids`. That
   verdict explains the subject-less teardown and the exact-host check. It does not
   explain why the code bypasses `anonymous()`. This is the same reasoning the
   verifier used to move CS-016 and CS-017 to F-101. The maintainer rule has no
   exception, and the grep-pin test cannot pass if these two stay hand-built, unless
   it has an allowlist. This draft includes them in the change list. If the
   maintainer wants them kept, the pin test needs a named two-entry allowlist with
   the reason. Either way, the inventory entries should be reconciled: add F-101 to
   their `finding_ids`, or remove them from F-101's `source_ids`.
2. **`conversation.py:1035` uses `not ctx.role` as its "not a member" check.** That
   is true for `""` and false for `"anonymous"`. None of the changed contexts reach
   `visible_project_ids`, so this change alters nothing there. But the check is weaker
   than `ctx.is_anonymous`, and the notification gates at
   `notification_center.py:1510` and `:1568` read `ctx.role` without checking
   `is_anonymous`. Should they be made to check `is_anonymous` (for example
   `not ctx.is_anonymous and ctx.role in _ESCALATION_ROLES`) as a follow-up? This
   draft leaves them as they are, to keep the change free of behaviour changes.
