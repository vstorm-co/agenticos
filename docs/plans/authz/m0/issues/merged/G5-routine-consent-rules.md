# G5: one authority rule for a routine's access review

## 1. Header

**Comment on #3433.** Not a new issue.

Why: #3433 (open) replaces source review, action consent, `action_mode` and
`tool_settings` with one access review behind one endpoint. Its implementation is
open PR #3488 (`feat/routine-access-review`, head `cc6d52e90a`, CONFLICTING;
#3434 closed without the redesign landing). Both findings concern checks that #3488
deletes or rewrites:

- F-205 (keys accepted by one review and refused by the other) disappears when the
  two reviews become one. #3488 already picks a rule. This comment asks #3433 to
  record that rule as the decision.
- F-204 (the app admin bypass is accepted on the request, then ignored at fire time)
  is carried over into #3488 and also reaches the new trust mode. It is a defect in
  the code #3433 is landing, so it belongs on #3433 as a requirement before merge.

A separate issue against `main` would describe code that #3488 deletes.

---

**Comment text:**

## 2. Problem

The authz inventory (M0) found two places where the routine owner's "may I decide
this?" check uses different rules for the same caller. Both are still present in
#3488.

- **App admin bypass (F-204).** U is a deployment app admin who is a *Member* in
  organization O, so U's member role lacks `approvals:decide`. O allows standing
  consent. When U opens the routine's review, `can_allow` / `can_waive` is true.
  This happens because the request context's `is_app_admin` grants every
  permission. U sets a tool that changes something to **Run freely** and the save
  succeeds. When the routine fires, the run rebuilds U from `member.role` without
  the flag, so standing consent does not hold. Every such call parks for approval,
  but the dialog still shows Run freely as allowed. In #3488 the same split also
  applies to **Trust the agent**. U can save `trust_agent`, but every fire then
  raises `RoutineTrustRefused` and the routine is blocked. Routine creation has the
  same problem: `initial()` stores `allow` and `delegates = allow` for U.
- **Keys (F-205).** On `main`, U's own key issued for `personal:consent` (the AI
  client plugin) can approve the sources a routine reads (`acts_in_person`). The
  same key is refused for action consent and for `/tools` narrowing (any
  `api_key_id`). It can still set `action_mode = agent`, which needs no
  `approvals:decide` at all (`_acts_as_themselves`). That gives three rules for one
  person. #3488 replaces them with one split, and nothing records that split as
  the intended rule.

## 3. The decision needed

One rule for the whole access review. It answers two questions: which credential
may make the decision, and whose authority the decision is checked against.

Recommended rule. It matches the agreed redesign ("every `allow` and trust mode
require `approvals:decide` + org flag") and the maintainer decision of 2026-12-04
(plan M2):

1. **Read, narrow, approve sources: the creator in person.** A console session or
   the creator's own `personal:consent` key may read the review and save it. That
   covers the source ceiling, `ask` / `off`, and removing `allow`. Impersonation,
   fired or routine contexts and publisher fallback are refused. This is
   `RoutineAccessService._human` in #3488. Sources only reach what the creator
   already may reach, and `personal:consent` keys exist for exactly this kind of
   decision.
2. **Release the approval queue: a console session only.** Three choices let work
   run without a person approving it: `allow` on a tool that changes something,
   `delegates = allow`, and `trust_agent`. These require `in_console`, with no key
   of any kind. This matches chat standing consent:
   `ApprovalService.can_remember_in_run` and `list_consents` refuse any
   `api_key_id`. #3488 already does this.
3. **The authority check uses the creator's member role, never the app admin
   bypass, on the request as well as at fire time.** `approvals:decide`, the
   organization flag (`chat_may_waive_approvals` or `routines_may_trust_agent`)
   and active membership are evaluated with one predicate. The save, the review's
   `can_allow` / `can_trust`, creation defaults, `effective`, the readiness count
   and the fire all call it. An app admin whose member role lacks
   `approvals:decide` is refused at save time with reason `permission`. Being an
   app admin does not let them set something the fire will later ignore. This is
   the M2 rule: "a request that would queue such work ... refuses at once rather
   than failing later". This is the change #3488 still needs.

The alternative for point 3 is to let the fire honour `is_app_admin`. The
maintainer decision forbids that: deferred work never carries the bypass.

## 4. Change list

Against #3488 head `cc6d52e90a`. Line numbers are in that commit.

| `file:line` | symbol | today | change to | why |
|---|---|---|---|---|
| `backend/app/services/routine_access.py:343-357` | `allow_blocked` | `in_console(ctx)`, then `ctx.has(Perm.APPROVALS_DECIDE)` on the request context, which holds every permission for an app admin | Keep `in_console(ctx)` on the request context. Evaluate `approvals:decide` and `chat_may_waive_approvals` with the creator's member-role principal (`member_repo.get_active`, `role=member.role`, no `is_app_admin`). No active membership gives `permission`. | The request must apply the same predicate that `allow_holds` applies at call time (rule 3, F-204) |
| `backend/app/services/routine_access.py:360-366` | `allow_holds` | Builds `AuthContext(role=member.role)` and calls `allow_blocked`, whose console check then passes trivially | Make this the shared member-role predicate (for example `_member_may_allow(db, organization_id, user_id) -> reason \| None`). `allow_blocked` calls it after `in_console`, and the run calls it directly. When M1 `principals.py` lands, the deferred-origin principal method replaces the hand-built context. | One rule, defined in one place, for the request and the fire |
| `backend/app/services/routine_sources.py:1383-1394` | `trust_blocked` | `ctx.has(Perm.APPROVALS_DECIDE)` on whatever context it is given. Request callers pass the bypass context, and the fire (`routine_authority.py:388-393`, `check_in`) passes a role-only context. | Resolve the creator's member-role principal inside the function, or take one built by the shared helper. Callers no longer pass a request context for the permission part. | Today an app admin Member can save `trust_agent` and every fire is then blocked with `RoutineTrustRefused` (F-102 class: accepted, then refused) |
| `backend/app/services/routine_access.py:454-457, 465` | `RoutineAccessService.review` | `allow_reason` and `trust_reason` come from the request context. `sources.current(ctx, ...)` checks trust with the bypass context. `effective` (line 494) already uses `allow_holds`, so the review can show `can_allow: true` while `effective` says the call asks. | Derive `can_allow` / `can_trust` and the trust status from the member-role predicate | The dialog must not offer a choice that the run will ignore |
| `backend/app/services/routine_access.py:599, 629-647` | `RoutineAccessService.replace` | Refuses `allow`, `delegates = allow` and `trust_agent` only on the request-context check | Refuse with `permission` when the member-role predicate fails. Keep the `console` refusal as it is. | Refuse at save time rather than fail later (M2) |
| `backend/app/services/routine_access.py:694-722` | `RoutineAccessService.initial` | `can_allow = allow_blocked(ctx)` on the creating request, so an app admin Member's new routine stores `allow` and `delegates = allow` | Same predicate. The creator gets `ask` defaults where the member role cannot allow. | Creation would otherwise write settings that the run never honours |
| `backend/app/services/routine_access.py:329-340, 376-384` | `in_console`, `RoutineAccessService._human` | Rules 1 and 2 are implemented, and each docstring explains only its own half | No behaviour change. State in `_human`'s docstring that reading and narrowing take `acts_in_person`, while releasing approvals also takes `in_console`, and give the reason. | Records the F-205 decision in the code |
| `docs/design/routine-access.md` (#3488), routine section of `docs/governance.md`, `docs/permissions.md` Layer 1 | — | The two-tier key rule is described only implicitly. The app admin exception is not mentioned. | Add one paragraph: who may save what (session or `personal:consent` key, versus session only), and that Run freely / Trust the agent check the creator's *member role*, so an app admin's bypass does not apply. Do this in all four locales. | The documented rule is the decision. Layer 1 currently implies that the bypass applies everywhere inside an organization. |

Only if a fix has to reach `main` before #3488 merges (optional; severity is low):

| `file:line` | symbol | today | change to | why |
|---|---|---|---|---|
| `backend/app/services/routine_actions.py:343` | `RoutineActionService.review` | `can_waive` uses `ctx.has(Perm.APPROVALS_DECIDE)` (with the bypass) | Member-role check, as in `routine_authority.py:787-794` | F-204 on `main` |
| `backend/app/services/routine_actions.py:369-379` | `RoutineActionService.replace` | Refusal uses `ctx.has(Perm.APPROVALS_DECIDE)` (with the bypass) | Same member-role check | F-204 on `main` |

No `main` stopgap is proposed for F-205. #3488 deletes all three rules
(`routine_actions.py:265-278`, `routine_sources.py:442-451`,
`agent_trigger.py:1466-1469`), and narrowing one of them now would only add churn.

## 5. What must not change

- **The fire-time check stays without the bypass.** `allow_holds`,
  `RoutineAuthority.check_in` and `_creator_context` must keep building the creator
  from `member.role` with no `is_app_admin`. The maintainer decision of 2026-12-04
  requires this for work with no person acting. The fix moves the request toward
  the fire, not the other way round.
- **`in_console` stays a request-credential check.** It must not move to the member
  principal. A key or a run never releases the approval queue, whatever the role.
- **`_human` keeps accepting `personal:consent` keys** for reading, narrowing and
  approving sources. Refusing them would break the AI client plugin flow, and it
  would not protect anything that the creator's own session cannot already do.
- **Organization settings stay unchanged.** `OrganizationService.update`
  (`organization.py:533-537`) checks `approvals:decide` on the live request. That
  is a live decision about the organization, not deferred work, so it keeps the
  request principal.
- **Revoking and narrowing need no permission.** Removing `allow`, or moving to
  `ask` / `off`, stays open to the creator in person, as revoking standing consent
  is today (`test_disallowed_standing_consent_can_still_be_revoked`).
- **Grandfathered reviews are out of scope.** Do not reinterpret the grandfathering
  of migrated routines here.

## 6. Tests to add

In `backend/tests/integration/` beside #3488's `test_routine_access*.py`:

1. **An app admin Member.** `GET /access` returns `can_allow: false`,
   `allow_blocked_reason: "permission"`, `can_trust: false`. `PUT` with `allow` on a
   tool that changes something gets 403. `PUT` with `trust_agent` gets 403.
   Creating a routine stores no `allow` and `delegates = ask`.
2. **An app admin Admin** (member role holds `approvals:decide`). The save is
   accepted, and at fire time the tool runs with `consented_by` set to U. Trust mode
   is admitted. This shows the fix uses the member role and does not refuse app
   admins outright.
3. **Request and fire agree.** For each caller in {Owner, Admin, Member, Viewer,
   app admin Member, app admin Admin}, `review().can_allow` equals
   `allow_holds(...)`, and `can_trust` equals the fire-time `trust_blocked`. This is
   one parametrized test and the regression for F-204.
4. **The credential matrix.** Callers: {session, `personal:consent` key, ordinary
   key, impersonation, fired/routine context}. Operations: {read, save sources,
   save `ask`/`off`, save `allow`, save `trust_agent`}. Expected: the session may
   do everything. The `personal:consent` key may read, save sources and save
   `ask`/`off`, and gets `console` for `allow` and trust. All other callers are
   refused. This pins rules 1 and 2 (F-205).
5. A non-member app admin is refused before any review is read. This already holds
   through organization resolution, so the test only pins it.

## 7. Supersedes

F-204 and F-205 from the M0 authorization inventory
(`docs/plans/authz/m0/findings.yaml`; inventory entries R-023, R-024, R-025, R-031).
These replace the separate drafts.

## 8. Open questions

- **Should rule 3 be written once in `principals.py` (M1) or locally in #3488
  first?** The recommendation is a local helper in #3488 that the M2
  routines/triggers PR then replaces with the deferred-origin principal.
- **Should an app admin get an explicit reason?** The proposal reuses
  `permission`. A distinct `member_role` reason would explain why someone who
  "has every permission" is refused, at the cost of one more enum value in the
  API and console.
- **Chat standing consent has the opposite problem.** `ApprovalService._may_remember`
  uses `member_context`, which carries `is_app_admin`, so an app admin Member's
  remembered chat consent is honoured. #3488's `in_console` docstring calls the
  routine rule "the same rule as standing consent in a chat", and it is not the
  same for app admins. This is tracked under F-107 (member_context carries the
  flag) and is not part of this change. Whoever fixes F-107 should confirm that
  the two rules then match.
- **#3488 is CONFLICTING and last updated 2026-12-02.** If it is split or
  re-landed, apply the change list to whichever branch carries `allow_blocked` and
  `trust_blocked`.
