# AgenticOS – Centralizing Access Control: Analysis and Migration Plan

Status: in progress · Date: 2026-12-03 · Updated: 2026-12-31 (Q7-A / Q2-as-today
closed; **M7 F0–F5** landed; Q5 closed **engine-filter-query**; **M8** deleted the
three legacy helpers; **[M9](#m9-retire-list-reach-kwargs)** landed 2026-12-21;
**[M10](#m10-resolve-the-principal-once)** in progress (principal resolved once;
`AuthContext` and `context_facts` retired; exit verification still open);
leftover conversation, custom-role, and admission rules now decide on the
engine with the same allow/deny; **[M11](#m11-unify-sharing-decisions)** plans
named share Actions on the same engine; remaining data paths are in
[REMAINING_DATA_PATHS.md](REMAINING_DATA_PATHS.md); former
`OPEN.md` / `FILTER_QUERY_PLAN.md` folded into this plan) · Target repo:
`agenticos` (backend: `backend/app`)

M0–M3 are done. M4 (execution identities / `org:act` / F-106–F-108) is
snapshotted as the m5 base; remaining M4 exit items stay on the m4 worktree.
M5 domain backlog is complete; **M6 in progress** on `authz-centralization`
(reader + bypass unification). **[M10](#m10-resolve-the-principal-once)** has
collapsed `AuthContext` into `Principal` and deleted `context_facts`; exit
verification is still open.
**M7** shipped engine-owned list reach and the Q5 tenant predicate on 2026-12-16.
**M8** deleted `resolve_access` / legacy `accessible_ids` / `visible_resource_ids`
(2026-12-17). **[M9](#m9-retire-list-reach-kwargs)** dropped authz-encoded `see_all` /
reach `shared_ids` and KB `see_all_org` / `listing_view_reach` (**2026-12-21**):
list paths are product `Select` + `filter_query` + execute before count/pagination.
`shareable_list_reach` / `collections_view_reach` remain inside `authz/` for
`filter_query` / `accessible_ids`. Non-reach product uses (e.g. dataset
`edit_ids`/`run_ids`, agent `archive_shared_ids`, workflow waiting-question scopes)
stay as-is.

All numbers below are approximate `grep` counts over `backend/app` (tests excluded),
taken on 2026-12-03. They indicate scale, not exact totals. Re-check them before
acting on them.

---

## 1. Goal

Have **one package**, `services/authz`, that answers two questions for every kind of
actor in the platform (people, API keys, MCP clients, agent runs, workflow runs,
routines/triggers, public widgets, chat channels, system jobs):

1. **Who is acting, and with whose authority?** (principal resolution)
2. **May this principal perform this action on this resource?** (authorization decision)

Call sites should *ask a question and get an answer*, not assemble the rule themselves
out of helper functions.

**End state: inside that package, two separate components answer the two questions.**

- The **principal service** answers question 1 with **facts only**: who acts, for
  whom, how they authenticated, whether they are present, which organization, their
  membership and role, whether the account is an app admin. It decides nothing.
- The **decision engine** answers question 2. Every rule lives there: admission to an
  organization, turning a role into permissions, the app admin bypass, the in-person
  rules, and every per-resource rule.

Today decisions live in three places (§3.4). M1 gathered the named principal
constructors. From M2 the engine owns each migrated rule; the principal reports
facts. Remaining `AuthContext` construction and remaining policies leave on that
same pattern, not by finishing every constructor before any further policy.

---

## 2. Key concepts (glossary)

| Term | Meaning in this document |
|---|---|
| **Authentication (authN)** | Establishing which credential is presenting itself: a browser session, an API key, an MCP token, a run credential. Produces *facts* ("came in with API key K of user B"). |
| **Authorization (authZ)** | Deciding what may be done. Uses the facts from authN as input (e.g. "an API key may not approve this call" is an authZ rule that uses an authN fact). |
| **Principal** | The identity a decision is made for. Has two sides that can differ: the **actor** (who/what is physically acting: a person, an agent run, a workflow run, an anonymous visitor, a chat account) and the **subject/authority** (whose permissions are used). |
| **Delegation** | Using someone's authority when they are not at the keyboard. Example: a routine fires and runs as its *creator*; a public widget runs as its *publisher*. This is not authentication: nobody signs in at that moment. It is a rule about whose authority applies. |
| **Tenant / tenant isolation** | AgenticOS is multi-tenant: one deployment hosts many organizations. Almost every row has `organization_id` and almost every query filters by the caller's organization. This is the most basic authorization layer: a missing filter leaks data between companies. |
| **Current role** | Permissions are evaluated against the member's role *now*, not when a long-running process started. A run that started while the user was `builder` must stop acting as `builder` once they are demoted or removed. |
| **Monotonic rule** | More authority never gives less access: adding a role, permission or grant can only add allowed actions. `effective = max(role scope, grant)` is monotonic. |
| **Non-monotonic rule** | Having more can mean being allowed less. Example: an org owner may not approve a call that only the run's own person may approve. Such rules need explicit **forbid/deny** semantics. |
| **PDP / PEP** | Policy Decision Point (where the decision is computed) / Policy Enforcement Point (where the decision is enforced: a route, a tool wrapper, a workflow dispatcher). |

---

## 3. Current state in AgenticOS

### 3.1 What is already centralized

The repo already has a central authorization core. See `docs/permissions.md`, skill
`permissions-rbac`, `AGENTS.md`.

Three independent layers:
1. **Deployment**: `users.is_app_admin`. Bypasses permissions inside organizations the
   user is a member of; held accountable by the audit log.
2. **Organization role**: `organization_members.role` (`OrgRoleName`: owner, admin,
   builder, operator, member, viewer). Roles are composed in code from permissions
   (`Perm`), which come in two kinds:
   - **global**: binary, org-wide;
   - **resource**: carry a `Scope` (`NONE < OWN < SHARED < TEAM < ALL`).
3. **Per-row**: `owner_user_id` and `visibility` (`private | team | org`) on the row,
   plus `resource_grants` (`read < use < edit < edit_data`) given to a person or a group.

Core pieces:

| Piece | Location | Role |
|---|---|---|
| `Perm`, `Scope`, `OrgRoleName`, `ROLE_PERMS`, `assignable_roles` | `backend/app/core/permissions.py` | permission catalog |
| `AuthContext` (frozen dataclass) | `backend/app/core/permissions.py:525` | the principal, built once per request |
| `ResourceType` (12 instances: collection, agent, skill, context, table, workflow, secret, artifact, dataset, event_source, project, mcp_connection) | `backend/app/services/access.py:50` | the `key` used in `resource_grants`, the `view`/`edit` permissions, and the allowed visibilities |
| `resolve_access(db, ctx, resource, perm, resource_type=…) -> bool` | `services/access.py:160` | single-row decision: tenancy → role scope → grant (≈190 calls / 85 files) |
| `accessible_ids` | `services/access.py:229` | batch decision, used for per-row UI flags such as `can_edit` (≈94 calls) |
| `visible_resource_ids` | `services/access.py:293` | list filtering; returns `None` = "role reaches everything, don't filter" (≈33 calls) |
| `require(*perms)` | `api/deps.py:1631` | route gate for collection routes (≈210 uses) |
| Principal constructors | `get_auth_context`, `get_path_org_context` (`api/deps.py`), `ApiKeyService._caller` (behind `authenticate` and `context_for_key`, `services/api_key.py`), `member_context`, `acting_member`, `decider_context`, `publisher_context`, `agent_context` (`services/access.py`), `job_context` (`services/api_key.py`), `_principal_context` (`services/workflow_execution/dispatcher.py`), `AgentTriggerService._creator_context`, `AuthContext.anonymous` (`core/permissions.py`) | build `AuthContext` for each origin |

Repo rule (`AGENTS.md`): collection routes use `require(...)`; per-resource routes
delegate to a service that uses `resolve_access`. A role gate must not reject access
that a resource grant allows.

### 3.2 What `AuthContext` is used for (not only authorization)

| Use | Example | ≈ uses |
|---|---|---|
| Tenant isolation | `ctx.organization_id` passed to repository queries | 2200 |
| Authorization decisions | `ctx.has(Perm…)`, `scope_for`, `resolve_access`, `accessible_ids`, `visible_resource_ids` | 540 |
| Attribution | `owner_user_id=ctx.subject_id`, `created_by=…` | 490 |
| Audit | `record_audit(actor_user_id=ctx.subject_id, …)` (`core/audit.py:149`) | 260 |
| Routing personal data | `subject_is_publisher_fallback`, `fired_as_creator` decide whose memory store a note lands in (bug #788) | ~a dozen files |
| Recording who asked | `channel_identity_id` (decides no permission) | 110 |
| Budgets, approvals | keyed on the context's person (per `AuthContext` docstring) | not counted |

**Consequence:** a wrongly resolved principal is not only an access bug. It can also
produce a wrong record author, a wrong audit entry, a budget charged to the wrong
person, or data written into the wrong person's store.

For agent runs, the context is **not** carried through whole. `AgentDeps` holds plain
`user_id`/`organization_id`. When a tool needs authority, it rebuilds a context through
`acting_member` (`services/access.py:381`), using the member's role **at the moment of
the call** (`member_repo.get_active`), or `None` if they are no longer an active member.

### 3.3 Gaps

1. **The principal is built in many places.** 71 direct `AuthContext(...)`
   constructions (M0 inventory, `construction_sites.yaml`), beyond the named
   constructors. Examples:
   - `services/voice/session.py`, `services/channels/prompts.py`, `services/channels/mentions.py`;
   - `services/agent_trigger.py`, `services/routine_authority.py`, `services/proactive/*`;
   - `services/workflow_exposure.py`, `services/virtual_tables/triggers.py`, `services/api_runs.py`;
   - `commands/bootstrap.py`, `commands/seed_skills.py`.

   Each site decides on its own who the principal is and whether to re-check the
   current state. M0 reviewed them one by one.
2. **The principal is a flat set of ~15 flags.** `user_id`, `channel_identity_id`,
   `subject_is_publisher_fallback`, `fired_as_creator`, `api_key_id`, `key_scopes`,
   `key_internal`, `source_run_id`, `source_conversation_id`, `routine_*`,
   `principal_agent_id`, `agent_grants`, … Meaning
   comes from combinations, e.g. `acts_in_person`. Impersonation lives outside the
   context, in `current_impersonator()` (≈39 calls).
3. **The decision is a `bool`.** Each call site separately decides between 403 and 404
   (≈513 `raise AuthorizationError`, ≈545 `raise NotFoundError`; not all are
   authorization). Approval, step-up ("recent sign-in") and consent are separate
   mechanisms, not decision outcomes.
4. **Many rules live outside the core:**
   - type-specific `if` branches inside `resolve_access` (SKILL platform-skill protection,
     TABLE delegated to `task_access.table_access`, AGENT + `agents:run` excludes `read` grants);
   - ≈187 direct `ctx.has(Perm.X)` and ≈30 `scope_for`;
   - ≈146 `is_app_admin`;
   - ≈48 manual `owner_user_id ==` comparisons;
   - rules that exist only inside services: workflow-run cancellation, page `edit_data`,
     ownership transfer, widening shares.
5. **Non-monotonic rules exist and have no first-class home.** Known examples:
   - personal knowledge base: owner only, even an org admin with `Scope.ALL` cannot write
     (`services/collection_access.py:84`, `writable_kb`);
   - approving a platform call: only the run's own person, signed in by session, not via
     API key and not impersonated; an owner with `approvals:decide` may reject but not approve
     (`services/approvals.py:127` `answers_for`, `:154` `may_approve`);
   - conversations: no cross-user read, not even for admins;
   - page data-sharing consent: owner "as themselves" only;
   - personal memory and personal MCP: guarded by `acts_in_person` /
     `may_delegate_personal_mcp` rather than by role.

   Their total number is unknown.

History shows that scattered rules caused real bugs (cited in repo docs/docstrings):
- #640: `publisher_context` was implemented twice;
- #696: the role-assignment ceiling compared the literal string `"admin"`;
- #788: a stranger's note landed in the widget owner's memory;
- #1028: the frontend role picker disagreed with the backend.

### 3.4 Where decisions live today: three places

`AuthContext` is not a plain record of facts. Decisions are made in three places:

| Place | What it decides | Examples |
|---|---|---|
| 1. **The constructors**, before a context exists | who gets a context at all, and with which flags | `get_auth_context`: a non-member who is not an app admin gets 404, a non-member app admin is admitted with `role=""`; `member_context` / `acting_member`: `None` if no longer an active member; `decider_context`: `get`, not `get_active`; `publisher_context`: a departed publisher falls back to `viewer`; `_caller`: a revoked key is refused, `is_app_admin` only with `deployment:admin`; each constructor decides whether to carry `is_app_admin` (F-106, F-107, F-646) |
| 2. **`AuthContext` itself** (`core/permissions.py`) | what the context may do, computed from its fields | `permissions` (role → `ROLE_PERMS`; `is_app_admin` → every `Perm` at `Scope.ALL`; narrowed to `key_scopes`); `has`, `scope_for`; `key_allows`; `acts_in_person`; `may_delegate_personal_mcp`; `subject_id` refusing without a person (a guard, not a rule: it stays, see §5 [B]) |
| 3. **The services** | access to one resource or one action | `resolve_access`, `accessible_ids`, `visible_resource_ids`, `may_approve`, `writable_kb`, ≈187 direct `ctx.has(...)` |

The end state (§1) moves all three into the decision engine:
- place 1: origin refusals move with each migrated path (M2 started; M4 finishes
  admission / deferred origins); the bypass rule lives in the engine from the
  first migrated path (M2), not as an effective flag set at construction;
- place 3: M3–M5, by action or resource;
- place 2: helpers moved in M5; remaining thin readers + dual-path bypass
  removed in M6 (unify onto engine / `Principal`, then collapse `AuthContext`).

---

## 4. Two worked examples (why "one function" is not enough)

Cast: **Ania**, org owner; **Bartek**, member; **Admin**, deployment app admin.

### 4.1 Writing to a knowledge base (`writable_kb`)

| Situation | Result | Why |
|---|---|---|
| Bartek writes to his own personal KB | ✅ | he is the owner |
| Ania writes to Bartek's personal KB | ❌ | personal = owner only, role does not help (**non-monotonic**) |
| Bartek via a read-only API key, own KB | ❌ | key lacks `collections:edit` |
| Bartek writes to an org KB | depends | `resolve_access`: role scope or grant |
| Bartek writes to an app-scope KB | ❌ | app admin only |

The shape is *principal + action + resource*. It fits a central decision function,
but it needs a **forbid** rule for the personal branch.

### 4.2 Approving an agent's platform call (`may_approve`)

Bartek asks the Architect agent to publish his agent. The call is parked, waiting for
approval, and runs with Bartek's authority.

| Situation | Approve | Reject |
|---|---|---|
| Bartek, browser session | ✅ | ✅ |
| Bartek via his own API key | ❌ | depends only on `approvals:decide` |
| Ania (owner, has `approvals:decide`) | ❌ | ✅ |
| Admin impersonating Bartek | ❌ | depends only on `approvals:decide` |

Rejection goes through `may_decide`, which admits anyone with `approvals:decide`. The
"in person" condition is checked only for approving. The answer depends on:
- a **relation** other than ownership ("the run's person");
- **authentication facts** (session vs key, impersonation);
- the **state of the event** (`always_asks`, `platform_call`, `content_hidden`, `tool_id`).

It is non-monotonic: more authority does not help.

### 4.3 Conclusion

Both rules *can* live in a central decision point, but only if that point supports:
1. relations other than `owner_user_id`;
2. authentication context as an explicit input;
3. forbid (deny-overrides) rules.

Mainstream models (ABAC, XACML, Cedar, OPA, Zanzibar-style ReBAC) do this. The current
`resolve_access` (`max(scope, grant)`) does not, by design. Its list fast path
(`Scope.ALL` → no filtering) relies on monotonicity.

---

## 5. Target architecture

Two public layers. Everything else is internal to the module.

```
 request / agent tool / workflow node / routine / widget / channel
            │
   [A] Principal resolution ─────► AuthContext (who acts, whose authority, how authenticated)
            │   ▲
            │   └── from M3: [A] asks [B] `org:act` (admission) before it returns a
            │       context, until every data access goes through [B] (§9 question 5)
   [B] Decision engine ◄── action catalog (Perm)
            │          ◄── resource type registry (shareable + other; attributes + relations)
            │          ◄── named policies per (resource type, action): permit + forbid
            ▼
        Decision(allowed, reason, hide_existence, requires)
            │
   Enforcement adapters ─► 403 / 404 / tool error / PrincipalRevokedError / UI flags
            │
        Audit (denials and sensitive grants, with reason)
```

### [A] Principal resolution service (`services/authz/principals.py`)

All authorization services live in one package, `backend/app/services/authz/`:
`principals.py` (M1), the decision engine and `Decision` (M3), and `policies/` (M4,
M5). External callers import from the package root (`app.services.authz`); the
modules inside are package-internal, as for any thick domain in
`.claude/rules/architecture.md`.

The service is a class, `PrincipalService(db)`, following the repository's service
convention (`ApiKeyService(db).context_for_key` is already a principal constructor
in that shape). It has one public method per **identity origin**, not one generic
function. Existing differences between origins are often intentional. For example,
`member_context` reads `member_repo.get_active`, while `decider_context` reads
`member_repo.get` and admits a non-member app admin.

| Method | Replaces | Input | Principal | Rule kept |
|---|---|---|---|---|
| `from_request` | the non-member refusal and the `AuthContext(` in `get_auth_context`, `get_path_org_context` (a key-authenticated request never reaches it: both return `caller.context` from `for_api_key`) | resolved user + membership + org (not `Request`) | signed-in person | current role; a non-member app admin is admitted with an empty role (reachable only from `get_path_org_context`, see the admission table below); otherwise `NotFoundError` |
| `for_api_key` | the `AuthContext(` in `ApiKeyService._caller` | an authenticated key + its issuer + their membership (already loaded) | the issuer, narrowed to the key's scopes | current role ∩ key scopes; app admin only with `deployment:admin` |
| `for_member` | `member_context` | organization + user | member, current role | `None` if not an active member |
| `for_agent_tool` | `acting_member` | agent run's identifiers (text) | run's person, current role; admin fact forced off (Q7-A via `for_tool_member`) | `None` → refused if no longer an active member |
| `for_job` | `job_context` | starter + optional API key | starter, narrowed to the key now | key revoked → `AuthenticationError`; no personal memory |
| `for_trigger_fire` | `AgentTriggerService._creator_context` | stored trigger creator | creator | event-fired: memory read-only |
| `for_workflow_dispatch` | the principal part of `_principal_context` | `execution_principal_user_id` | starter | re-checked every node, else `PrincipalRevokedError` |
| `for_public_surface` | `publisher_context` | publisher + chat identity | publisher | missing, departed or deactivated publisher → `viewer` |
| `for_continuation` | `decider_context` | decider of an approval | decider | as their own request would be |
| `for_agent_identity` | `agent_context` | agent + chat identity + explicit grants | the agent itself, no member, no role | reaches only its `agent_grants` plus `use` on its own agent; reads nothing (a stranger on a line that answers as the agent) |
| `system` / provisioning | – (added with its first M4 caller) | – | explicit system or first-owner setup principal | bootstrap, seed commands |

The origins share building blocks, which become private methods of the class:
load the user and check it is active, read the membership (`get_active` or `get`),
narrow to an API key's current scopes, and build the context with its markers
(`subject_is_publisher_fallback`, `fired_as_creator`, `routine_id`,
`channel_identity_id`). Each public method reads as a short recipe over them.

Two rules keep the shared helpers from erasing intentional differences:
- **Differences are required arguments, never defaults.** Which membership read
  (`active_only=`) is passed explicitly by every origin, and so is whether
  `is_app_admin` is carried (see "The app admin bypass" below), so each method states
  what it does and a change to one origin is a one-line diff in that method.
- **No class hierarchy and no strategy object per origin.** One class with flat
  methods; nothing varies at runtime.

#### Today's refusals, and where they go

The "Rule kept" column above holds decisions: refusing a non-member, returning `None`,
falling back to `viewer`, refusing a revoked key, carrying the bypass. In M1 they move
word for word, so M1 changes no behaviour. Unmigrated origins keep those refusals
until their path moves. From M2, each migrated path reports facts from the
principal service and lets the engine decide (direct classification owns
submission and execution there; the knowledge-gap half of F-102 is fixed).
Remaining origin refusals become engine policies as M3–M5 migrate their paths.
The principal service then only reports facts (member or not, account active or
not, publisher departed, key revoked, app admin, execution, credential).

**Admission** is the first such rule: may this principal act inside organization X at
all, before any question about a particular resource? It becomes the policy
`org:act` (resource: the organization, written like `api_key:create`), whose branches
are today's per-origin differences:

`get` and `get_active` below differ on the **account**, not the membership:
`get_active` also requires that the user can still sign in; deactivating a user leaves
their membership row in place (`repositories/member.py`).

| Origin | Admitted when (today) |
|---|---|
| `from_request` | a membership row (`get`); otherwise 404. A non-member app admin is admitted with an empty role only from `get_path_org_context`: on `get_auth_context` the branch is unreachable, because `get_active_organization` has already answered 404 to every non-member, app admins included |
| `for_api_key` | the issuer is an active member of the key's organization. Checked in `_caller`'s authentication part, which stays in `ApiKeyService`; M3 decides whether this check becomes part of `org:act` |
| `for_member`, `for_agent_tool` / `for_tool_member` | `get_active`; otherwise `None`. Tools force `account_is_app_admin=False` (Q7-A) |
| `for_job` | `get_active`; otherwise `None`. Started with a key: through `_caller`, a revoked, deleted or foreign key → `AuthenticationError` |
| `for_trigger_fire` | `get_active`; otherwise `None` |
| `for_workflow_dispatch` | an active user and `get_active`; otherwise `PrincipalRevokedError` |
| `for_continuation` | a membership row read with `get` (so a deactivated account still passes), or a non-member app admin |
| `for_public_surface` | always; a missing, departed or deactivated publisher acts as `viewer` |
| `for_agent_identity` | always; it carries no person and reads nothing |

The app admin rows (the non-member app admin in `from_request` and
`for_continuation`) are left as they are until the app admin rules are settled
together at the end of the centralization: the `app_admin_bypass` policy in M5 and
§9 questions 2 and 6.

**Where admission is enforced is separate from where it lives.** Today's
organization check in `resolve_access` is not admission: it only compares the row's
organization with `ctx.organization_id`, and a non-member's context for organization
X carries X, so it passes that check on every row of X. In the end state every policy
must therefore also check admission (`is_in_org`: a member of X, or an app admin where
`org:act` allows it); only then is a non-member refused by whatever check runs first.
And today much of the code asks
no question at all: ≈2200 uses of `ctx.organization_id` filter queries directly, 79
route files take a plain `Auth` with no `require` gate, and attribution, audit and
budgets read the context without deciding anything. All of them assume that holding
an `AuthContext` means "admitted to this organization". So until every data access
goes through the engine (`filter_query` instead of a raw `organization_id` filter,
§9 question 5), the principal service calls `authorize(principal, "org:act", org)`
before it returns a context, and refuses there. The rule lives once, in the engine;
the early call is only the enforcement point. The early call goes only when both
hold: §9 question 5 is done, and every policy checks admission as above.

`for_agent_tool` keeps its own method as a parse of the run's text identifiers onto
`for_tool_member` (Q7-A: tools never get `app_admin_bypass`). It is a distinct origin
(a tool acting for the run's person mid-run); the parse and the "no person, no
context" handling belong in one place, not in its ≈12 call sites. Live sockets /
console keep bypass via `for_socket_member` / `for_member`.

#### The app admin bypass

Today the bypass is one flag. When `is_app_admin` is set, `AuthContext.permissions`
(`core/permissions.py`) grants every permission at `Scope.ALL`, so whoever builds the
context decides whether the bypass applies. `member_context` always carries it, while
it serves both live requests (`approvals.py`, `mcp_app.py`) and deferred work.

Whether the bypass applies depends on two **facts** and one **rule**:

| | What it is | Who knows it |
|---|---|---|
| Fact 1 | The account is an app admin (`users.is_app_admin`, read now) | the principal service, which reads the user row |
| Fact 2 | **Execution and credential**: is this a live request with a presented deployment credential (session, or a key carrying `deployment:admin`), or deferred work with none? | **only the caller**: the request, the socket, the job, the run |
| Rule | The bypass applies only if the account is an app admin **and** this check is a live request with a qualifying credential (maintainer decision, 2026-12-04) | should live in **one** place (the engine, from M2 on migrated paths) |

Today the rule is scattered: each construction site applies its own version of it,
which is how F-106, F-107 and F-646 arose.

**The facts come in from outside; the rule lives in the decision engine for every
migrated path.** M2 already does this for direct knowledge-gap classification:
`Principal.account_is_app_admin` is a fact; `_admin_bypass` in
`AuthorizationService` combines that fact with `execution` and credential facts.
Do not collapse those into a single `Presence` derived from token-expiry handling
(`started_earlier` only relaxes expiry for work already started; presentation and
expiry are separate).

1. **Record facts the caller knows, never an `app_admin` outcome.** A request
   reports session or key, impersonation, and whether a key's OAuth grant carries
   `deployment:admin`. A job reports that no deployment credential is presented.
2. **One private rule in the engine** decides whether the bypass applies for this
   check. A job never gets it. A presented key gets it only with
   `deployment:admin`. Legacy `AuthContext.is_app_admin` remains an effective
   bypass flag for unmigrated callers until those paths move.
3. **Per-origin constructors keep reporting today's flags until their path
   migrates.** `for_member`, `for_job`, `for_api_key` and the rest stay as M1 left
   them for unmigrated callers. When a path migrates, it gains an explicit facts
   method (as `request_facts` / `direct_job_facts` did) and the engine decides.
4. **A run that must later rebuild authority records what must survive the
   handoff** (subject, credential reference, scope ceiling, delegation markers),
   not yesterday's role or a permanent "present" flag. Re-read mutable authority
   at execution. Settle §9 question 7 before migrating live agent tools.

How this lands per milestone:

| Milestone | Bypass work |
|---|---|
| M1 | Done. No behaviour change: each method carries `is_app_admin` exactly as today through `_context(..., app_admin=...)`. |
| M2 | Done for direct classification. Engine owns `_admin_bypass` from `execution` + credential facts; jobs never get it. Fixes the knowledge-gap half of F-102. |
| M3 | KB read/write policies use the same engine helpers; reasons name the bypass when it was why a check passed. |
| M4 | Migrating origins stop setting an effective bypass on deferred work (F-106, F-107, F-108). Facts stay on the principal; the rule stays in the engine. |
| M5 | Remaining actions use the same rule; `AuthContext.permissions` stops applying the bypass for migrated readers. |
| M6 | Migrate remaining thin readers off construction-time bypass; stop setting effective `is_app_admin`; then drop the flag. |

Boundaries: `from_request` takes the already-resolved user and membership, so request
state, attribution and MFA stay in `api/deps.py` and the service stays HTTP-free.
What stays in `get_auth_context` / `get_path_org_context`: the API-key early return
(`caller.context`), reading the membership (`_membership_read` reuses the one
`get_active_organization` stored on `request.state`), the MFA check, run after
`from_request` so a non-member still gets 404 before any MFA question, and
`_attributed`. `get_path_org_context`'s 404 for a key whose organization is not the
path's is also a rule ("a key acts only in its own organization"); it stays in
`deps.py` in M1 and moves with org admission in M4 (or waits for
`org:act`). The workflow dispatcher keeps its `workflows:run` / `workflows:edit`
re-check; only "who is acting" moved in M1, "what may they do" is M3 onwards for
migrated actions.

The API-key principal is split along the same line as `from_request`.
`ApiKeyService._caller` does two jobs today; only the second moves:

| Job | Question | Where |
|---|---|---|
| Authentication | Is this key real and still usable, and whose is it? Key status (revoked, expired, or expired but `started_earlier`); load the issuer's membership (`get_active`), `User` and organization and refuse if any is gone or inactive; `KeyCaller` details (prefix, name, surface, `deployment_admin_granted`). The secret check and `last_used_at` are already in `authenticate`. | stays in `ApiKeyService` |
| Principal | Given that issuer and that key, what may this caller do? The `AuthContext`: current role, `key_scopes`, the internal-key fields (`key_internal`, `source_run_id`, `source_conversation_id`) and the bypass rule (`is_app_admin` only when an OAuth grant carries `deployment:admin`). | `PrincipalService.for_api_key` |

```python
# api_key.py: authentication only
async def _caller(self, key, now, *, started_earlier=False) -> KeyCaller:
    ...                                     # status, loads and refusals as today
    context = PrincipalService(self.db).for_api_key(key, issuer=issuer, membership=membership)
    return KeyCaller(user=issuer, organization=organization, context=context, ...)

# services/authz/principals.py: principal only
def for_api_key(self, key: ApiKey, *, issuer: User, membership: OrganizationMember) -> AuthContext:
    return self._context(
        user_id=key.user_id, organization_id=key.organization_id, role=membership.role,
        app_admin=issuer.is_app_admin and _deployment_admin(key),
        api_key_id=key.id, key_scopes=..., key_internal=key.internal, ...)
```

- Callers do not change: `authenticate` (live: `api/deps.py`, `ws_auth.py`, the
  platform MCP), `context_for_key` (deferred: workflow dispatch, API runs,
  `job_context`, transfers, the embedding probe) and `personal_mcp_context` still go
  through `_caller`.
- `for_api_key` takes rows authentication already loaded and reads nothing, as
  `from_request` takes the resolved user and membership.
- Imports go `api_key → authz`. `principals.py` imports the `ApiKey` model, not
  `ApiKeyService`; where `for_job` and `for_workflow_dispatch` narrow to a key through
  `context_for_key`, the cycle is broken when the code is written (a local import or
  the service passed in).

`AuthContext.anonymous` stays a classmethod on `AuthContext` in `core/`: it is a pure
constructor of the type (no database, no rule about whose authority applies), and
`PrincipalService` and `agent_context` build on it.

Invariant for all methods: **evaluate against current state** (active account, active
membership, current role); `for_agent_identity` is the one exception: it carries
no person's authority, so it reads nothing. The output stays today's `AuthContext`, so the ~279 files
that *read* it do not change in M1–M5. M6 collapses it toward the existing
`Principal` facts shape (§1 / §6 M6), not a third nested type.

### [B] Decision engine

Public functions:
```python
authorize(principal, action, resource, context=None) -> Decision   # single row
filter_query(principal, action, query) -> Select                   # lists (today: visible_resource_ids)
accessible_ids(principal, action, resources) -> set[UUID]          # UI flags (today: accessible_ids)
```

Post-M6 implementation: **§6 M7** (`filter_query` F0–F5; Q5 closed
**engine-filter-query** 2026-12-16). **§6 M8** completes caller migration and
removes the engine's dependency on the legacy functions.
Migration workflow: `.claude/skills/authz-engine-migration/` (row → list → UI
batch per type; do not big-bang all rows before lists).

`Decision`:
```python
Decision(
    allowed: bool,
    reason: str,                 # "tenant_mismatch", "personal_not_owner", "key_scope", "not_in_person", ...
    hide_existence: bool,        # 404 instead of 403
    requires: None | "approval" | "step_up" | "consent",
)
```

#### Everything is a resource

Every decision is `authorize(principal, action, resource)`, including the ones that do not
look like resource access today. Resource types differ only in whether they have a
**default sharing policy**:

| Kind | Examples | Default policy |
|---|---|---|
| **Shareable resources** (owner, `visibility`, `resource_grants`) | agent, workflow, skill, knowledge base, secret, table | `max(role scope, grant)`; type-specific forbid rules may be added |
| **Other resources** (nothing to share) | parked tool call (approval), membership, API key, consent, organization | none: only the policies written for that type |

Modelling the "other" cases as resources:
- **approving a call**: resource = parked call, relation = the run's person, actions =
  `approval:approve` / `approval:reject`;
- **changing a role**: resource = the target membership, action = `member:change_role`,
  context = the requested role;
- **issuing an API key**: resource = the organization (the key does not exist yet), action =
  `api_key:create`, context = the requested scopes. This is the general rule for any
  *create*: the resource is the parent the new object is created in.

Today's `ResourceType` only covers the first kind. It assumes `owner_user_id` and
`visibility`. The registry has to be extended to the second kind as well.

#### Named policies

A **named policy** is a rule written as a separate, named unit, registered in the
authorization module under an action and a resource type. It is not an `if` inside a
service. Every action on every resource type has exactly one named policy. Shareable
resource types get the default `max(role scope, grant)` policy and may add rules to it.

Example: today `may_approve` lives in `services/approvals.py` and returns `bool`. As a
named policy:

```python
# services/authz/policies/approvals.py
@policy(action="approval:approve", resource=ParkedCall)
def approve(principal, call) -> Decision:
    if not call.runs_as_its_person:
        return permit_if(principal.has(Perm.APPROVALS_DECIDE), reason="needs_approvals_decide")
    if principal.subject != call.run_person:
        return deny("not_run_person")
    if principal.credential != "session" or principal.impersonator:
        return deny("not_in_person")
    return allow()
```

This gives:
- **One place**: the registry can list every action and the policy that governs it, so
  "where is rule X" always has one answer.
- **A stable identifier**: the policy and action name show up in `Decision.reason`, audit
  entries and tests.
- **One calling convention**: a call site calls
  `authorize(principal, "approval:approve", call)`, exactly as it would for an agent or a
  knowledge base.

Policy rules:
- **forbid wins over permit** (deny-overrides);
- policies used for lists must also be expressible as a SQL predicate, so lists can be
  filtered in the database.

Internal, non-public helpers: `is_in_org`, `current_permissions`, `owns`,
`grant_level`, etc. Policies are built from them. Call sites must not compose decisions
from them.

#### What the engine takes over from `AuthContext`

The decisions in `AuthContext` itself (§3.4, place 2) move into the engine too:

| Today on `AuthContext` | In the engine |
|---|---|
| `permissions` (role → `ROLE_PERMS`, narrowed to `key_scopes`) | `current_permissions`, an internal helper over the facts `role` and `key_scopes` |
| the bypass inside `permissions` | the named policy `app_admin_bypass` |
| `has`, `scope_for` | read through the engine; `ctx.has(Perm.X)` call sites (≈187) migrate to `authorize` |
| `key_allows` | an internal helper used by the default sharing policy |
| `acts_in_person`, `may_delegate_personal_mcp` | internal helpers (`in_person`, `delegates_personal_mcp`), used by the policies of the actions that need them (personal memory, `personal:consent`, `mcp:personal:use`, `approval:approve`). They are conditions several actions ask, not actions: action names come from the `Perm` catalog, where `personal:consent` and `mcp:personal:use` already exist |

During migration each of them becomes a thin method that calls the engine, so its
readers keep working; M6 removes them once nothing reads them.

`subject_id` stays on `AuthContext` (decided 2026-12-09). It returns `user_id` and
raises `AuthorizationError` when `user_id` is `None`, so its return type is `UUID`,
not `UUID | None`. It answers "is there a person at all?", not "is this person
allowed?": it fails only when code that needs a person (≈556 reads: the owner of a
new row, the actor of an audit entry, the decider of an approval, "mine" listings)
is reached by a context with none, which is a programming error, never a role or
grant outcome. That makes it a fact accessor with a guard, which belongs on the
facts-only principal. The legitimate subject-less contexts never reach those paths:
an agent acting as itself (`for_agent_identity`, built on `AuthContext.anonymous`),
and work with no person behind it (sandbox and browser teardown, retention, project
workspace cleanup, WhatsApp erasure, `rag` commands; the `system` principal from M2).
Routing it through the engine would make every attribution and audit write ask the
engine for the person's id.

---

## 6. Milestones

Principle: **behavior-preserving steps first, then migrations; a bug fix is always
its own PR, never mixed into a PR that moves code.** Each milestone is independently deployable and ends with a guard test
that prevents regression.

### M0: Inventory and safety net (no production code change)
- Table of all `AuthContext(...)` construction sites (file:line, identity origin,
  re-checks current state? yes/no, notes).
- List of authorization rules outside `resolve_access`, with non-monotonic ones flagged.
- Check issue and commit history for authorization bugs caused by scattered rules. This
  is the data that justifies or limits later milestones.
- **Characterization tests**: matrices principal × resource × action → expected result
  for key flows (agents, workflows, routines, widgets/channels, approvals, knowledge
  bases, API keys, impersonation).
- **Done when:** the matrices pass against current code and the inventory is reviewed.

### M1: Principal service (move, not facade)
- Create the `services/authz/` package with `PrincipalService` in `principals.py`
  (see [A]).
- **Move** the named constructors into it, not wrap them: the bodies of
  `member_context`, `acting_member`, `decider_context`, `publisher_context`
  (`services/access.py`), `job_context` (`services/api_key.py`),
  `AgentTriggerService._creator_context`, the principal part of the dispatcher's
  `_principal_context`, the construction core of `get_auth_context` /
  `get_path_org_context`, `agent_context`, and the `AuthContext` part of
  `ApiKeyService._caller` (as `for_api_key`; authentication stays, see [A]). Moved word for word, current
  differences included (F-102, F-106, F-107 and F-646 stayed as they were; the
  knowledge-gap half of F-102 is fixed in M2, the rest in M4/M5).
- Today's refusals move with their constructors and stay in the principal service
  for now, including `from_request`'s non-member 404 (see [A], "Today's refusals, and
  where they go"). They leave it from M3.
- App admin bypass: no behaviour change. Every method carries `is_app_admin` exactly
  as its old constructor did, through one private helper `_context(..., app_admin=...)`
  so later milestones change one place for legacy contexts. Migrated paths use
  engine `_admin_bypass` instead (see [A], "The app admin bypass").
- Delete the old functions and switch their callers (≈90 calls) to the service. No
  aliases: two names for one rule is how #640 happened. A delegating facade with no
  callers would be the speculative abstraction §7 rules out.
- Not moved in M1: the 71 raw `AuthContext(` sites and per-service private
  wrappers. M2 migrated direct knowledge-gap classification; the rest move with
  their flows in M4 (`ConversationService._member_ctx`,
  `conversation_environment_policy.current_actor`, `channels/prompts.linked_member`
  and similar).
- Before the move, confirm each moved constructor is pinned by the M0 matrices by
  mutation, as M0 did for its cases: break it, run the matrices, expect a failure.
  A sweep on 2026-12-09 (18 mutations over the constructors above) found three
  that no case caught, now pinned in M0: `acting_member` (M-RUN-106 to 109),
  `job_context`'s key branch (M-EVL-067) and `_caller`'s `deployment:admin` branch
  (M-WF-064, F-108). Two surviving mutations are not gaps: `_principal_context`'s
  `get_active` repeats the `user.is_active` check just before it, and
  `agent_context`'s `grants` has no caller that passes any. The sweep is
  `scripts/authz_mutation_sweep.py` (see `docs/plans/authz/m0/README.md`, "Mutation
  sweep"); its result before the move is
  `docs/plans/authz/m0/mutation_sweep/before-m1.json`. M1 fills each mutation's
  `after` location, runs the sweep again into `after-m1.json`, and `compare` must
  report identical outcomes and catching cases.
- Only `PrincipalService` is exported from `app.services.authz`.
- One PR (decided 2026-12-09), stacked on the M0 branch. A grep on 2026-12-09 finds
  169 references to the moved constructors in `backend/app` (imports and docstrings
  included) and 71 test files.
- No matrix case's `principal` or `expected` changes. What M1 makes stale is
  re-pointed at the moved code after the move, in the same PR, until
  `scripts/authz_inventory_check.py` passes: the one case naming a moved constructor
  (`entry_point: app.services.api_key.job_context`, `api_keys.yaml`), the `evidence`
  refs into the files the move edits (417 on 2026-12-09, in `access.py`,
  `api_key.py`, `deps.py`, `dispatcher.py`, `agent_trigger.py`), each file's
  `meta.commit`, and the locations and `equivalent_constructor` in
  `construction_sites.yaml`.
- The matrix harness changes in a few places that import
  or patch a moved constructor: `publisher_context`, `agent_context` and `job_context`
  in `test_authz_matrix_api_keys.py`, `test_authz_matrix_agents.py` and
  `test_authz_matrix_channels_widgets.py`, and
  `patch.object(AgentTriggerService, "_creator_context")` in
  `test_authz_matrix_routines.py`. They switch to the matching `PrincipalService`
  method.
- Add a unit test per origin covering its refusal paths (not a member, deactivated,
  departed publisher, revoked key, missing user, an app admin's key with and without
  `deployment:admin`), the module in the coverage and `ty`
  include lists, and a guard test that the moved constructors are defined only in
  `services/authz/` (the `AuthContext(` allowlist shrinks in M4).
- Update the constructor names in `docs/permissions.md` (and its translations), the
  `permissions-rbac` skill and `equivalent_constructor` in the M0
  `construction_sites.yaml`.
- **Done when:** the M0 matrices pass with no change to any case's `principal` or
  `expected`, the refs above are re-pointed and the inventory check passes, there are
  zero behavior diffs, and every caller of the moved constructors goes through
  `PrincipalService`.

### M2: Direct knowledge-gap classification, request through worker — **done**

Shipped on this branch. One complete live-to-worker path owns its rule in the
engine; other callers stay on `AuthContext`.

What landed:

- `services/authz/types.py`: `Principal`, `Execution`, `Credential`, `Action`,
  `KnowledgeBaseTarget`, `Decision` / `Reason` for this slice only.
- `PrincipalService.request_facts` and `direct_job_facts`: facts for an admitted
  request and for the direct classification job. Account admin status is a fact
  on both; the engine decides whether to honor it.
- `AuthorizationService` in `engine.py`: `_admin_bypass`, `_scope`, and
  `authorize` for `REQUEST_GAP_CLASSIFICATION` and `CLASSIFY_GAPS`. A job never
  gets the bypass. `classification_context` projects a checked principal into the
  legacy `AuthContext` shape for `writable_kb` / `SystemAgentRunner` without
  inventing a key, impersonator or publisher-fallback marker.
- `KnowledgeGapService.classify`: authorize submission, resolve job facts,
  authorize execution and classifier readiness under that job authority, then
  enqueue. `classify_direct_batch` re-resolves the same job facts each worker
  batch. `classify_batch` remains for the key-aware improvement path.
- No job-payload or schema change. Improvement-session classification is
  unchanged.

Matrix and findings:

- `M-PLT-072` → `authorization_error` (no job queued for a viewer-role app admin).
- `M-PLT-073` stays `authorization_error` for insufficient `runs:view` scope.
- F-102's knowledge-gap half is fixed; the coding-revert half remains open (M5).

The original area-by-area construction backlog is not this milestone's exit
criterion. It moves into M4 below.

### M3: One policy for knowledge-base rows and lists — **done**

Shipped on `worktree-authz-principals-m3` (branched from the m2 WIP). One engine
policy answers row, list and batch questions for knowledge bases.

What landed:

- `collection_policy.py`: one `allows_kb` / `listing_view_reach` for view and edit.
- `Action.COLLECTIONS_VIEW` / `COLLECTIONS_EDIT` on the engine; adapters and
  `CLASSIFY_GAPS` call that policy.
- Listings take `see_all_org` / grant ids from `listing_view_reach`, the same rule
  the org-row branch of `allows_kb` uses.
- `readable_kb` / `writable_kb` stay thin. Equivalence tests in
  `tests/test_kb_policy.py`; mutation sweep in `scripts/authz_kb_mutation_sweep.py`.

Prove that a single engine policy governs both individual decisions and list
filtering before migrating more origins.

- Add KB actions the engine owns end to end, for example `collections:view` /
  `collections:edit` (or named equivalents) covering org, personal and app-scoped
  bases. Keep today's contracts: personal ownership is non-monotonic; a personal
  owner may still **read** after leaving the organization but must not **write**
  with that organization's credential; app-scoped write stays deployment-admin.
- Move the single-row check, SQL list filter and batch/UI access helpers together.
  Reuse existing repository predicates where they already match the rule; do not
  invent a second sharing model.
- Keep `writable_kb` / `readable_kb` as thin adapters that call the engine until
  every caller migrates. Shadow-compare old and new answers while both exist;
  switch only when they agree.
- Extend `Principal` / `Action` / targets only as far as KB access needs. Do not
  build a full policy registry yet.

**Tests and sweep:**

- M0 knowledge-base matrix green; no unexpected `expected` flips.
- Equivalence: for the same principal, action and candidate set, SQL-visible IDs
  and batch IDs equal the individually allowed IDs. Apply the predicate before
  pagination.
- Mutation sweep targets: drop personal-owner forbid, ignore key ceiling, skip a
  grant, widen app-scoped write. Each must fail the intended matrix case.
- Inventory: re-point `rules.yaml` / evidence for moved KB rules; keep
  `authz_inventory_check` green.

**Done when:** one KB policy answers row, list and batch questions; M0 KB cases
pass; shadow mismatches are zero.

### M4: Execution identities and organization admission — **in progress**

Shipped so far on `worktree-authz-principals-m4` (branched from the m3 WIP):

- `Action.ORG_ACT` + `OrganizationTarget` in the engine; `_admin_bypass` covers
  `REQUEST` and `SOCKET` only (jobs / trigger / workflow / channel never).
- Facts methods: `trigger_fire_facts`, `workflow_dispatch_facts`,
  `socket_refresh_facts`, `linked_sender_facts`, `job_facts`.
- `for_trigger_fire` / `for_workflow_dispatch` gate on `org:act`; deferred
  constructors use `for_deferred_member` / `for_deferred_agent_tool`.
- F-106 live sockets carry `is_app_admin` (`M-AGT-043` → allowed).
- F-107 / F-108 deferred paths drop bypass (`M-RUN-109`, `M-WF-031`, `M-WF-064`
  flipped); F-646 comments on already-correct sites.
- Mutation sweep: `scripts/authz_m4_mutation_sweep.py` →
  `docs/plans/authz/m0/mutation_sweep/after-m4-live-deferred.json` (three
  faults, all `caught`; controls `M-AGT-042` / `M-RUN-108` / `M-CHN-035`).
- Still open for milestone exit: provisioning facts, remaining hand-built
  `AuthContext(` allowlist shrink, full M0 matrix green, inventory repin.

Migrate complete flows onto the facts contract, one path at a time. Absorb the
old constructor backlog here, ordered by flow rather than by file area.

- Add facts methods for the origins each flow needs (session/socket refresh, job
  with optional key, workflow dispatch, trigger/watch fire, linked sender,
  resumed run, public surface, agent identity, provisioning owner). Keep
  authentication and MFA at the request boundary.
- Centralize `org:act` in the engine. Until every data access goes through the
  engine (§9 question 5), keep enforcing admission before handing an organization
  to legacy code that assumes it.
- For deferred work, persist what must survive the handoff (subject, credential
  reference, scope ceiling, delegation markers), not yesterday's role. Re-read
  mutable authority at execution. Cover already-stored runs as well as new ones.
- Settle §9 question 7 before migrating live agent tools. Do not derive
  credential presentation from key-expiry handling.
- Land F-106, F-107 and F-108 as explicit behaviour fixes in the same PR as the
  matching matrix flips. F-646 documents already-correct deferred behaviour; it
  needs a facts method and comments, not an outcome flip.
- Shrink the `AuthContext(` allowlist as each flow stops building contexts by
  hand. Do not manufacture principals for tenant-only cleanup: those call sites
  take a tenant id (or `AuthContext.anonymous`) once the callee no longer
  requires a role. Notification recipient checks are visibility decisions, not
  permission for the delivery worker to act as the recipient.
- Hard-coded owner / first-owner setup paths get one provisioning facts method
  (or keep a justified allowlist entry); do not expose
  `for_provisioning(org_id, arbitrary_user_id)` that grants `OWNER`.

Suggested flow order: routines/triggers → channels/voice → workflows/API runs →
proactive/jobs → console sockets → commands/provisioning. One PR per flow.

**Tests and sweep:**

- Affected matrix files green each PR; full M0 matrix at milestone exit.
- Pure moves: preserve `expected`; compare mutation before/after with the same
  catching cases.
- Intentional fixes: change only the named cases; keep a positive control;
  record a new mutation baseline for the moved rule.
- Cases that must exist before flipping F-106/F-107/F-108: live socket with
  admin bypass, deferred work without it, key-started deferred work without
  `deployment:admin` bypass, demotion/revocation after enqueue.

**Done when:** migrated flows resolve facts through `PrincipalService` and ask
the engine; remaining hand-built contexts are an explicit allowlist; M0 green.

### M5: Remaining decisions by domain — **complete** (domain backlog)

Shipped so far on `worktree-authz-principals-m5` (branched from the m4 WIP):

- `approval_policy.py` owns parked-call decide/approve (person-only, key,
  impersonation, hidden content, deployment admin) and `personal_session`.
- Engine actions `approvals:approve` / `approvals:reject` + `ParkedCallTarget`;
  `ApprovalService.decide` enforces `Decision` via `PrincipalService.context_facts`.
- F-851: Inbox `pending_approvals` uses the same list reach as the queues;
  `M-APPR-046` → `allowed`.
- F-208: `GroupService` create/update/delete use `ctx.has`; app admin ceiling;
  `M-PLT-011`–`014` → `allowed`.
- Workflow queue/eligibility helpers live in `approval_policy`
  (`may_read_workflow_approvals`, `may_decide_workflow_step`, `personal_session`).
- Remember/resume: `can_remember_run`, `may_resume_parked` (R-305 / R-333).
- F-102 coding revert: `CodingTaskChangeService.revert`/`read` preflight
  `for_job` (no app-admin bypass) before enqueue / `can_revert`.
- F-924: widget/channel listings use `agents:view` (`M-CHN-009`/`023` → allowed).
- F-203: sandbox `see_all` listing excludes others' conversation workspaces
  (`M-PLT-070` → filtered_out).
- F-211: assistant `may_edit`/`may_publish` + listing sets need `org:settings`.
- F-961: personal App tasks need `artifacts:view` on the key (`M-ATK-017` → not_found).
- F-239: `served_many` matches `served` on log-reading pages (`M-ART-043` → filtered_out).
- F-971: knowledge sync re-asks `authorize` as the source creator (`M-INT-060` → refused).
- F-972: `connect_application_account` re-reads active membership (`M-INT-061` → refused).
- `personal_policy.py`: `in_person`, `session_as_themselves`, `consenting`, `is_person`,
  `delegates_personal_mcp`, page-data confirm; `AuthContext.acts_in_person` /
  `may_delegate_personal_mcp` are thin adapters; artifact consent, routines,
  watches, and creator-consent withdraw call it.
- `notification_content_policy.py`: inbox `ContentGate` permission branches
  (`DEGRADE`, `ORG_ADMIN_OR_APP_ADMIN`, `APP_ADMIN`, `RUNS_VIEW`,
  `CHANNELS_MANAGE`, `MEMBERS_MANAGE`); F-207 (`org:settings` via `ctx.has`).
- `authz/policies.py`: named `app_admin_bypass`, `effective_permissions`,
  `current_scope` / `holds_permission`, `key_allows`, `grantable_for_issuance`;
  `AuthContext.permissions` / `key_allows` are thin adapters.
- `membership_policy.py`: role change / remove / leave / transfer / invite
  ceilings; engine Actions `member:*`; `MemberService` + `InvitationService`
  enforce `Decision`.
- `api_key_policy.py` + F-901: issuance grantable from member role only
  (`M-KEY-008` → refused); `ApiKeyService` create/catalog enforce `Decision`.

**M5 domain migration complete** for the plan backlog (approvals, shareables,
consents/in-person, membership, API-key issuance, disclosure/notification,
coding-revert, `app_admin_bypass`). Remaining `ctx.has` call sites stay as thin
readers until M6; place-2 helpers live in `authz/policies.py`.

**Exit hardening (hygiene, not new domain scope):**

- Migrated domains register engine **Actions** and callers enforce **`Decision`**
  (membership / invite / leave / transfer, API-key issuance scopes, notification
  inbox content gates incl. org-admin branch, artifact consent confirm, approvals
  parked decide, etc.).
- Dual-path bypass: engine policies use `app_admin_bypass(principal)`; thin
  `AuthContext.permissions` / `ctx.has` keep construction-time `is_app_admin` for
  unmigrated readers (re-count before M6 — on the order of ~200 `ctx.has` /
  `is_app_admin` sites). M5 also *added* thin `ctx.has` on purpose (e.g. F-208
  groups / directory mappings); those are M6 migration targets, not leftovers
  from an unfinished domain move.
- `PrincipalService.context_facts` accepts optional `account_is_app_admin` so
  decide-on-context paths can separate account fact from key effective bypass when a
  `User` is available; prefer `request_facts` at admission.

Use `docs/plans/authz/m0/rules.yaml` as the backlog for any residual pins.
Leave thin compatibility methods for unmigrated readers until M6.

**Tests and sweep:**

- Domain matrix green (approvals table in §4.2 is the template).
- Mutation sweep breaks the named policy, not a service `if`.
- Inventory: every M4/M5-targeted rule is pinned, tested or listed in
  `meta.not_pinned`; update the inventory validator's milestone labels if they
  still say the old M4/M5 split.
- Grep of manual checks declining is progress, not the exit criterion.

**Done when (progress on `worktree-authz-principals-m5`):**

- [x] Each M5 backlog domain has a named policy module; callers enforce `Decision`.
- [x] `app_admin_bypass` is the single bypass rule for migrated engine paths.
- [x] Registration Actions + enforcement wired for membership, api_key issuance,
  notification org-admin, artifact consent confirm, approvals decide.
- [ ] M0 matrices green at milestone exit (re-run full sweep before merge; not
  claimed here).
- [ ] Hand off remaining thin readers + dual-path bypass to M6 (see §6 M6).

### M6: Unify readers and collapse the dual principal

Complete the end state in §1. **Not cleanup-only:** M5 left a large dual path
(engine `Principal` + `app_admin_bypass` vs construction-time
`AuthContext.is_app_admin` / `ctx.has`). `Principal` already carries the facts
shape (`subject_id`, `active_member_role`, `account_is_app_admin`, `execution`,
`credential`, `impersonator_id`, `key_scopes`, `deployment_admin_granted`). Do
**not** invent a third nested `subject` / `actor` / `credential` layout on
`AuthContext`; make the request-scoped bag map 1:1 onto those facts (or become
them), with `context_facts` as the bridge while both exist.

**Started on `authz-centralization` (2026-12-14):**

- `PrincipalService.holds` / `app_admin_bypass_for` bridge thin readers to engine
  helpers; pass `execution=` for deferred contexts.
- `AuthContext.permissions` / `has` / `scope_for` use `app_admin_bypass` via
  `context_facts` (compatibility path while call sites migrate).
- Migrated: `require` / `require_any` / `_refuse_missing`; F-208
  `group.py`, `directory/mappings.py`, `discord_role_mapping.py`.
- Wave 2: `onboarding`, `assistant`, `agent_registry`, `knowledge_base`,
  `dataset`, `collection_access`, `authoring`, `improvement_pipeline`,
  `agent_runner` → `PrincipalService.holds`.
- Wave 3: remaining `*.has(Perm…)` plus `scope_for` / `key_allows` call sites
  → `PrincipalService.holds` / `scope_for` / `key_allows` (engine helpers).
  Policy modules imported by the engine use `authz.principals` (not the package)
  to avoid import cycles; `access` lazy-imports `PrincipalService`.
- Harness: `scripts/authz_m6_mutation_sweep.py` breaks `app_admin_bypass` /
  `holds_permission`.
- Phase 1 thin permission readers done (`has` / `scope_for` / `key_allows` →
  engine bridges).
- Phase 2: `AuthContext` carries account / `deployment_admin_granted` /
  `execution` facts; `_context` no longer sets an effective bypass.
  `context_facts` / `holds` / projections use those facts; policy readers use
  `app_admin_bypass_for`.
- **Phase 3 done:** decision methods removed from `AuthContext`
  (`has` / `permissions` / `scope_for` / `key_allows` / `acts_in_person` /
  `may_delegate_personal_mcp`). Call sites and tests use
  `PrincipalService.holds` / `scope_for` / `key_allows` /
  `effective_permissions` and `personal_policy` helpers.
- **Phase 4 (construction allowlist):** guard test
  `test_authz_construction_allowlist.py` + empty
  `docs/plans/authz/m6/construction_allowlist.yaml`. Remaining hand-built sites
  moved onto `for_provisioning_owner`, `for_deferred_member` (agent_runner
  resume), `for_notification_visibility`, `for_channel_prompt_reader`, and
  `AuthContext.anonymous` (project teardown). Exit still needs full M0 green,
  `inventory --final`, and carve-outs listed or closed (Q7/Q2/Q5 closed).

**Sequence (required order):**

1. **Migrate remaining thin readers.** Move `ctx.has` / `permissions` /
   `scope_for` / `acts_in_person` / `may_delegate_personal_mcp` / `key_allows`
   call sites onto the engine: named `Action` + `Decision` where the check is a
   policy, or `holds_permission(principal, …)` / domain helpers where it is a
   pure permission look-up. Include paths M5 deliberately left on thin readers
   (F-208-class role gates). Behaviour changes only in finding-fix PRs with
   matrix updates.
2. **End the dual-path bypass.** Stop constructors / `_context` from setting an
   *effective* admin flag. Account admin stays a fact
   (`account_is_app_admin`); only `app_admin_bypass(principal)` decides. Prefer
   `request_facts` / explicit facts methods over reconstructing facts from a
   legacy context.
3. **Prepare for [M10](#m10-resolve-the-principal-once).** Remove decision
   methods from `AuthContext`. Keep `subject_id` as a guarded fact accessor
   (attribution / audit), not a policy. M10 retires the remaining conversion
   and makes `Principal` the single representation.
4. **Construction allowlist.** Delete remaining hand-built authorization
   contexts outside `services/authz/` (plus the explicit allowlist of
   non-principal sites). Guard tests: no new policy decisions outside
   `services/authz`; no new effective-admin flag at construction. Repository
   `organization_id` filters stay (tenant isolation, not a second engine).

**Carve-outs (do not claim full §1 purity without them):**

Machine list: `docs/plans/authz/m6/carve_outs.yaml`.

| ID | Status | Notes |
|---|---|---|
| **Q7** | **closed** (Q7-A) | Tools never get `app_admin_bypass`; socket/console live may. |
| **Q2** | **closed** (Q2-as-today) | Freeze current personal-data surface rules; no admin read-all migration. |
| **Q5** | **closed** (engine-filter-query) | F5: engine tenant predicate on listables; filters + HTTP/deferred `org:act` retained. |

Q5 is closed; holding an `AuthContext` may still imply HTTP/deferred admission
until inventory justifies peeling constructor `org:act` (see `carve_outs.yaml`).

**Harness:** rebuild variant contexts through the principal service; assert
outcomes through the engine (not via `ctx.has`). Mutation sweep breaks
`app_admin_bypass` / named policies, not construction-time flags.

**Done when:** no decision methods on `AuthContext`; constructors do not set an
effective-admin flag; only justified sites construct contexts; thin-reader
grep is empty (or allowlisted with reason); M0 green; inventory `--final`
passes for the migrated surface; carve-outs listed or closed (Q5 closed via M7 F5).

### M7: Engine-owned `filter_query` and Q5 tenant/admission

**Status:** F0–F5 landed 2026-12-16 on `authz-centralization`; **Q5 closed**
(**engine-filter-query**). Skill:
`.claude/skills/authz-engine-migration/` (per-type order `authorize` →
`filter_query` → `accessible_ids`).

**F0 (2026-12-16):** `AuthorizationService.filter_query`; `SeeAll`/`Empty`
(`list_reach.py`); listable `COLLECTIONS_VIEW` predicate; engine
`listing_view_reach` shim on the KB listing path.

**F1 (2026-12-16):** KB list vertical on engine reach — `accessible_select`
(product scopes only); default `list_accessible` → `filter_query`; public path no
longer calls `listing_view_reach` / `see_all_org` + `get_accessible`; `Empty`
predicate drops org rows only (APP/personal stay in product select).

**F2 — complete (2026-12-16, incl. F2.1):**

- `shareable_list_reach` / `shareable_list_predicate` in `list_reach.py` (org
  tenant + `visible_to_caller`; shareable `Empty` → `false()`).
- Listable actions: `Action.AGENTS_VIEW`, `Action.WORKFLOWS_VIEW`,
  `Action.SKILLS_VIEW` on `LISTABLE`; row reads on agents / workflows / skills
  call `authorize` + typed targets (engine shareable path still uses
  `resolve_access` internally until policies deepen).
- Primary lists on `listing_select` + `filter_query`: `agent_registry`
  (`list_agents` / `list_labels` / `any_visible`), `workflow_registry.list`,
  skills (`list_skills` / arrange / categories / gallery installed).
- **F2.1 closed:** `agent_presence._visible` and `group_sharing._candidates`
  on `filter_query`; no production `visible_resource_ids` outside
  `access.accessible_ids`.
- **Accepted shims (not F2 blockers):** agent-adjacent listings that still
  thread `shareable_list_reach` → repo `see_all` / `shared_ids` (triggers,
  workflow facade/stats, scoring, conversation); `shared_with_me` grant
  lookups in agent/skill listing builders; `AGENTS_CONFIGURATION` on
  non-workflow agents still via `may_view_configuration`.

**F3 (2026-12-16):**

- `LISTABLE` / row `authorize` for artifacts, secrets, datasets, projects,
  context, event sources, tables (+ `AGENTS_RUN`).
- Primary lists on `listing_select` + `filter_query` (or
  `shareable_list_reach` → legacy repo kwargs where Select migration was
  deferred): artifacts, secrets, datasets, projects, context, event sources,
  tables; F2 leftovers (presence/triggers/facade/stats/scoring/group_sharing/
  conversation/agent archive+run grants) cleared of `visible_resource_ids`.

**F4 (2026-12-16):**

- `AuthorizationService.accessible_ids` on shareable actions (`perm_for_action`
  / `shareable_list_reach` over candidate rows — not N× `authorize`, and not
  `visible_resource_ids`).
- `access.accessible_ids` shim: mapped `(resource_type, perm)` → engine;
  unmapped perms still use the legacy inline path (until those actions register).
- `visible_resource_ids` remains only in the **unmapped** batch fallback in
  `access.accessible_ids`. Neither the mapped path nor the engine calls it.

**F5 (2026-12-16) — Q5 `engine-filter-query`:**

- Listable predicates **AND** an engine-owned tenant clause:
  **shareables** `organization_id == principal.organization_id`;
  **collections** non-ORG scopes OR matching `organization_id`.
  `SeeAll` / `Scope.ALL` still skips visibility/grant reach only (tenant still
  applies).
- **No Postgres RLS** this milestone. Repository/product `organization_id`
  filters remain defense-in-depth (~2200 sites).
- **HTTP admission** (`get_active_organization` / membership) and **deferred**
  `org:act` on `for_trigger_fire` / `for_workflow_dispatch` **kept** until
  inventory shows every data access is engine-gated; F5 v1 did **not** drop
  early `org:act`-only enforcement.
- Row `authorize` on migrated shareables/KB gains **admission**
  (member or `app_admin_bypass`) alongside tenant checks.

**Problem:** `authorize(principal, action, resource)` decides one row. Listings
still use `visible_resource_ids` / `see_all` + grant ids (`None` = role reaches
everything). Moving that helper into `authz/` is not enough — lists need an
engine API whose SQL form matches the row policy on `Principal`.

**Goal:** one list API on the authorization engine — same named policy as
`authorize`, expressed as a SQL predicate — so services stop assembling reach
from `visible_resource_ids`.

```python
authorize(principal, action, resource, context=None) -> Decision   # single row
filter_query(principal, action, query) -> Select                   # lists
accessible_ids(principal, action, resources) -> set[UUID]          # UI batch
```

**Invariant:** for every fixture row of a migrated type,
`authorize` allows ⟺ the row appears in `filter_query`’s result set.

**Non-goals:** list-as-N-`authorize`; collapsing `SeeAll` (`None`) into `[]`;
putting search/sort/pagination into the policy; requiring every action to have
a SQL form (only **listable** actions); claiming Q5 closed after reach-only
work (F0–F4).

**Contracts**

| | Today (list helpers) | Target |
|---|---|---|
| Subject | `AuthContext` | `Principal` (bridge via `principal_from_ctx` until readers migrate) |
| Action | `Perm` + `ResourceType` | Same action catalog as row (`collections:view`, …) |
| Reach encoding | `None` \| `list[UUID]` to the service | Internal to the engine; services never see `see_all` / grant ids |

Every **listable** action registers a named policy with (1) **row**
`decide(principal, resource) -> Decision` and (2) **list**
`predicate(principal, table) -> Clause | SeeAll | Empty`. `SeeAll` = do not AND
a visibility/grant predicate onto org rows (tenant/admission still apply when
F5 lands). `Empty` = principal cannot hold the action → `0=1`, never “see all.”

Call-site pattern: services own product filters; the engine owns who may see —
`q = await authz.filter_query(principal, Action.AGENTS_VIEW, q)`.

**Phases**

| Phase | Deliver | Done when |
|---|---|---|
| **F0** | `AuthorizationService.filter_query`; `SeeAll`/`Empty`; registry listable `predicate`; shim one path (e.g. KB `listing_view_reach`) | API exists; one list path uses it; existing list tests pass |
| **F1** | KB vertical: named policy = today’s `allows_kb` / `get_accessible`; drop `listing_view_reach` / `see_all` kwargs on public path | No KB list site reads `visible_resource_ids` / `listing_view_reach`; list/detail agree on fixtures |
| **F2** | Default shareable predicate; migrate agents, workflows, skills | Those services no longer call `visible_resource_ids` for list reach |
| **F3** | Artifacts/pages, secrets, datasets, leftover call sites | `visible_resource_ids` gone from production (or test-only alias) |
| **F4** | `accessible_ids` via engine (`shareable_list_reach` over candidates, not N `authorize`) — **done 2026-12-16** | Mapped UI batch on engine; shim `access.accessible_ids`; parity tests; `visible_resource_ids` not on batch path |
| **F5** | **Q5** — engine tenant predicate on listables; row admission on migrated shareables/KB; no RLS; constructor/deferred `org:act` retained — **done 2026-12-16** | `engine-filter-query` shipped; `carve_outs.yaml` Q5 → `closed` |

| Layer | What it centralizes | Closes Q5? |
|---|---|---|
| F0–F4 | **Reach** (who sees which rows inside an admitted org) | No |
| F5 | **Tenant on listables** (+ row admission on migrated types); not all data paths engine-gated yet | Yes (carve-out) |

**Test bar (every migrated type):** row ↔ list equivalence on M0 matrix cases;
`Scope.ALL` → `SeeAll`; anonymous / no subject → empty never `SeeAll`; key
ceiling: list must not show what `authorize` would refuse; authz predicate
before limit/offset.

**Exit checklist**

- [x] `filter_query` public; listable policies registered with predicates (F0–F3, 2026-12-16)
- [x] KB + default shareables + remaining list sites migrated (F1–F3, 2026-12-16)
- [x] `visible_resource_ids` gone from production list reach (legacy helper / unmapped batch fallback only)
- [x] `accessible_ids` on engine (F4, 2026-12-16)
- [x] Q5 path chosen and shipped — **engine-filter-query** (**F5**, 2026-12-16)
- [x] §1 [B] list line matches code; `carve_outs.yaml` Q5 updated (closed)

**References:** today’s list encoding `services/access.py`
`visible_resource_ids`; KB wrapper `collection_policy.listing_view_reach`;
KB SQL form `repositories/knowledge_base.get_accessible`.

### M8: Retire the three legacy access helpers

**Status:** done (2026-12-17). The three definitions are removed from
`backend/app/services/access.py`; [dependency baseline](m8/legacy_access.txt) is
empty; the AST guard passes. Callers use `AuthorizationService.authorize` /
`filter_query` / `accessible_ids`. The rest of `access.py` (ResourceType
constants, scope/grant maps, `can_read_workflow_task`, …) remains. Full backend
suite / M0 matrices / mutation compare still belong in the merge verification
pass.

**Starting point** ([post-M7 inventory](m7/FULL_COVERAGE_GAP.md), `backend/app`,
2026-12-17; counts are `await` sites, not distinct policies):

- **Row:** `resolve_access` → `AuthorizationService.authorize`. The 191 calls
  include the engine's own `_authorize_shareable` and the org KB policy in
  `collection_policy.allows_kb`. Moving only service callers leaves both dependencies.
- **List:** `visible_resource_ids` → `AuthorizationService.filter_query` for
  product queries. M7 removed direct list calls, but some services still pass
  reach as `see_all` / `shared_ids`. The one remaining helper call is a **batch**
  fallback; retire it with the batch migration, not with a SQL query.
- **Batch:** `access.accessible_ids` → `AuthorizationService.accessible_ids`.
  The 100 direct calls still use the old signature. Mapped calls already delegate;
  the agent-identity branch and unmapped fallback do not.

**First changes (2026-12-17):**

- `authz/shareable.py` now owns the shared row and agent-grant checks. The engine
  and org KB policy no longer call `resolve_access`; that function delegates to
  the shared policy for remaining callers. The policy still takes `AuthContext`.
- Event source listings use engine SQL and direct batch actions for use/edit.
  Event source detail and attachment checks still need caller migration.
- [Dependency baseline](m8/legacy_access.txt): **189** row calls, **98** batch
  calls and **1** fallback call in `backend/app`. The AST guard also tracks
  imports and mock targets in Python tests and tooling. After migrating callers,
  run `uv run python tests/test_authz_legacy_access.py` from `backend/` and review
  the removed entries. Dynamic arguments are recorded as expressions; verify
  their possible values and principal origins when migrating each type.

**Migration order**

1. **Inventory and lock behaviour.** Group callers by resource type, action and
   principal origin, including dynamic `(resource_type, perm)` pairs, imports,
   aliases, test patches and scripts. Record current outcomes in the M0 matrices
   or characterization tests. Guard against new legacy dependencies and shrink
   the baseline as each type moves.
2. **Move one resource type at a time, row → list → batch.** Finish each
   applicable step and its tests before moving to the next type.
   - **Row:** move shared scope/grant rules into engine-owned policies first.
     Both shareable and org KB decisions use those policies directly, never
     through a wrapper that would call `authorize` recursively. Migrate callers
     to `Principal`, `Action` and a typed target; preserve denial and 403/404
     behaviour. Keep distinct APP/personal KB, managed-table and platform-skill rules.
   - **List:** replace remaining authorization kwargs with a product `Select`
     and `filter_query` before counts or pagination. Keep search, sorting and
     `shared_with_me` narrowing in product SQL; engine reach still applies.
     Remove obsolete reach parameters once their callers move.
   - **Batch:** pass the principal, named action and candidate rows directly.
     Cover every pair actually requested, not every org-level `Perm`. Preserve
     agent grants and anonymous outcomes explicitly; extend principal facts where
     necessary rather than inventing a member identity. No fallback to the old
     helpers or one `authorize` query per candidate.
3. **Retire the compatibility layer.** Move test doubles, fixtures, scripts and
   matrix references to the new interfaces. Replace temporary old-vs-new tests
   with independent expected outcomes. Remove the unmapped fallback and any
   re-exports; tighten the guard to zero legacy dependencies.

**Exit checklist**

- [x] No production, test or tooling dependency on any of the three legacy
  functions, including inside the engine. The guard distinguishes the old
  `access.accessible_ids` from the retained engine method of the same name.
  (`legacy_access.txt` empty; `test_authz_legacy_access` green, 2026-12-17)
- [x] For the same principal, action and candidate set, batch IDs equal allowed
  row IDs; where listable, the filtered query returns those IDs within the same
  product selection. Cover tenant boundaries, ownership, direct/group grants,
  key ceilings, live/deferred execution, agent identities and anonymous callers.
  (characterization + engine accessible_ids / filter_query suites retargeted)
- [x] Remove all three definitions together. Focused authz suites green with
  helpers absent (544 tests including legacy guard / resource / workflow /
  accessible_ids + retargeted patches). **Still before merge:** type checks,
  full backend coverage gate, M0 matrices and mutation comparison — no
  replacement aliases or skipped tests.

**Boundary:** M8 retires these APIs, not every tenant data-access path. Keep
HTTP/socket admission, deferred `org:act` and product tenant filters. Removing
those checks requires the separate full-coverage inventory (§9 question 5).
### M9: Retire list-reach kwargs (`see_all` / `shared_ids`)

**Status:** landed **2026-12-21**. **Done means** no service or repository API
passes **authorization reach** as `see_all`, reach-`shared_ids`, or KB
`see_all_org` / `listing_view_reach`. Each listable read builds a product
`Select`, runs `AuthorizationService.filter_query`, then executes before
count/pagination. Product filters (search, sort, pagination, archive windows,
`shared_with_me` grant-id narrowing) stay outside the engine; `shared_with_me`
applies product narrowing, then `filter_query` for reach.

**Why (post-M8):** M7 shipped `filter_query`; M8 moved row/batch callers off the
legacy helpers. Several list surfaces still ask the engine (or a twin) for reach,
then **re-encode** it for the repo (`SeeAll` → `see_all=True`, else grant ids →
`shared_ids=`). That duplicates the list predicate and keeps authz SQL in
repositories. Inventory of shim files: [m7/FULL_COVERAGE_GAP.md](m7/FULL_COVERAGE_GAP.md)
(“List shims”).

**Instruction (per path)**

> For list paths that still pass **authz reach** as `see_all` / `shared_ids`
> (or KB `see_all_org`): drop those kwargs. Build a **product** `Select` →
> `await authz.filter_query(principal, Action.…, q)` → `db.execute`. Reach lives
> only in the engine.

**Do**

- Migrate one surface (or small family) at a time; keep row `authorize` parity.
- Prefer returning / composing a SQLAlchemy `Select` from the repo (or building
  it in the service); do not pass SQL strings.
- Join as needed so the listable model’s columns are in scope for the predicate
  (e.g. triggers join `Agent`, then `Action.AGENTS_VIEW`).
- Keep product-only uses of grant id lists (notably `shared_with_me`), archive
  windows, and other non-reach filters — those are not authz encoding.
- Delete `_visible_*` helpers that only implement owner / org / `shared_ids`
  once every caller of that repo path is on `filter_query`.
- Retarget tests that patch `see_all` / `shared_ids` / `listing_view_reach`.

**Do not**

- Delete `shared_ids` everywhere — only where it stands for **list reach**.
- Put search, sort, limit/offset, or archive product rules inside the policy.
- Claim full tenant coverage or peel constructor `org:act` (still §9 Q5 /
  full-coverage inventory).

**Exit checklist**

- [x] No production `see_all=` / reach-`shared_ids=` / `see_all_org=` on list
  authz paths (`rg` over `backend/app`, 2026-12-21); `listing_view_reach` gone.
- [x] Migrated lists: product `Select` + `filter_query` before count/pagination.
- [x] `shared_with_me`: product grant-id narrowing, then `filter_query` (no skip).
- [x] Docs / `permissions-rbac` / authz-engine-migration skill describe
  product-`Select` + `filter_query`, not repo reach kwargs.
- [x] Tests retargeted off repo `see_all` / reach-`shared_ids` / `list_visible`
  reach kwargs (2026-12-21). Remaining `list_visible` names are eval/service-
  connection product APIs, not authz reach kwargs.
- [x] Row ↔ list equivalence on M0 cases re-confirmed per type after M9
  (2026-12-21): agents, workflows, knowledge bases, artifacts, integrations,
  routines, plus the remaining characterization matrices.

**Boundary:** M9 finishes list **encoding**. It does not move org admission,
attribution stamps, or unrelated domains onto the engine.

### M10: Resolve the principal once

**Status:** in progress. `Principal` is the identity type. Origins, helpers,
policies, and consumers take the resolved principal. `AuthContext`,
`context_facts`, and `as_auth_context` are gone from `backend/app` and from
`backend/tests` except the construction allowlist guard. Exit verification
below is still open, so the checklist stays unchecked.
**Goal:** call the appropriate `PrincipalService.for_...()`
once at each identity boundary and pass the returned `Principal` through the
entire flow. Delete `PrincipalService.context_facts` without replacing it with
another adapter or a constructor call at every authorization check.

Outcomes below are binding. Type shape, PR slices, and later origin order are
left to the implementing agent, as long as those outcomes hold.

**Today vs M10**

| | Today | M10 |
|---|---|---|
| Identity | `AuthContext` travels; `Principal` is rebuilt at each check | One facts bag, resolved at the identity boundary |
| Conversion | `context_facts` and reverse `*context(principal)` projections | No adapter, no second identity type |
| Checks | Engine takes `Principal`; policies and helpers still take `AuthContext` | Engine, helpers, and policies consume the resolved principal |
| Lifetime | Snapshot vs re-resolve is implicit per origin | Resolve once per boundary; re-resolve on actor change, parked resume, or required membership/credential refresh |

**Contract**

- Resolve fresh facts for each request, job start, trigger fire or workflow
  dispatch. Re-resolve when the actor changes or a flow requires a fresh
  membership or credential check. Never reuse a snapshot across parked steps.
- Carry **all required non-authorization metadata on `Principal` as facts**,
  including audit and attribution IDs, channel identity, publisher fallback,
  run and conversation provenance, and routine dispatch metadata. Preserve
  credential, impersonation, execution and agent-grant facts too. No parallel
  `AuthContext` or metadata bag, computed permissions or effective bypass flag.
- Represent anonymous visitors and agents acting without a user explicitly.
  Keep `subject_id` guarded for operations that require a person.
- Constructors report facts only. The engine decides; entry points enforce
  existing admission checks before handing the principal to downstream code.
  Moving `org:act` out of a constructor does **not** remove the gate (§9 Q5).

**Before starting**

- Close or carve out leftover M6/M4 verification so M10 is not stacked on an
  unfinished exit.
- Pin the few product choices that change the type: where the facts bag lives,
  and which admission/refusal gates stay at the entry point (§9 Q5 / Q8).
  **Pinned for the first slice (2026-12-21):** `Principal` stays in
  `services/authz/types.py`; leftover M6/M4 verification is carved out;
  admission/`org:act` stay at the existing entry points; unmigrated handlers
  may still receive an `AuthContext` projection of the already-resolved
  principal until their origin moves.

**The facts bag**

- One principal type carries who acts, whose authority, how they authenticated,
  and the non-authz metadata consumers already read from `AuthContext`
  (attribution, channel, fallback, provenance, grants).
- Subject-less identities are explicit; a person-required operation still fails
  closed via a guarded subject accessor. No computed permissions or effective
  bypass on the bag.

**Decisions**

- `authorize`, `filter_query`, `accessible_ids`, permission helpers, and named
  policies take the resolved principal directly.
- Engine-internal projection back to `AuthContext` goes away with the adapter;
  policies must not need a second identity to decide.

**Resolution**

- Each identity boundary resolves fresh facts once and passes that principal
  through its consumers. Shared services accept it; they do not reload or
  infer origin.
- Re-resolve only when the actor changes or the flow requires a fresh
  membership/credential check (tools, parked steps, resume). Do not freeze a
  run-start snapshot, and do not rebuild identity at every check.

**Migration**

- Move one origin and its consumers together, starting with
  `for_workflow_dispatch(run)`: resolve the current member and credential once,
  preserve the intersection of current and admitted key scopes, and return a
  `Principal`. The dispatcher enforces `org:act` before loading the workflow,
  then uses that same principal for workflow and ancestor checks and passes it
  to node handlers. Later origins may follow in whatever order keeps each PR
  independently true.
- Tests and docs move with the origin. Prefer a shrinking allowlist over a
  big-bang rename. Shared services accept the caller’s principal; they do not
  infer its origin or reload the identity.

**Exit checklist**

- [ ] `context_facts` and equivalent conversions are gone from `backend/app`
  and `backend/tests`; one principal per boundary, metadata preserved. No
  second identity type remains.
- [ ] `authorize`, `filter_query`, `accessible_ids` and permission helpers
  consume the resolved principal directly. Tests verify repeated checks within
  one flow do not trigger another identity resolution. M0 outcomes,
  admission/denial, impersonation, and fresh role/key checks on resume stay
  intact.

**Verification todos** (2026-12-24). Leave the exit boxes unchecked until these
pass. Do not treat the local unit run as milestone exit.

- [ ] Re-run the unit suite where Docker, `jq`, and podman are available. The
  last local run was `25 failed, 43802 passed, 171 skipped`. Remaining failures
  were mostly environment: `test_compose_browser_network.py`,
  `test_images_workflow.py` (`jq` missing), `test_app_release.py` (`jq` missing),
  `test_release_throughput.py` (`docker buildx`), `test_projectfs_deployment.py`
  (`docker compose`), and `test_podman_compose.py`. Two non-Principal leftovers
  also need a decision, not an M10 rewrite: `test_deployment_profile.py`
  audit-chain (`LOGFIRE_TOKEN` is set, so the mocked scalar order shifts) and
  `test_bedrock_models.py` cancellation (`_ListingStopped`).
- [ ] Run the integration suite against the test Postgres on `localhost:5433`
  (`POSTGRES_HOST=localhost POSTGRES_PORT=5433`). It was not run: the Docker
  daemon was unreachable and nothing was listening on 5433. Include
  `tests/integration/test_routine_sources.py` after the grant patch moved to
  `app.repositories.resource_grant.list_shared_ids`.
- [ ] Re-run the M0 characterization matrices and confirm admission/denial,
  impersonation, and fresh role/key checks on resume still match.
- [ ] Confirm resolve-once beyond the existing conversation case:
  `tests/test_services_conversation.py::TestConversationServiceListConversations::test_the_requests_context_spares_a_second_membership_read`
  passed in the unit suite and asserts a passed `Principal` does not call
  `member_repo.get_active` again. Add or point at coverage that repeated
  `authorize` / `filter_query` / `accessible_ids` checks in one flow do not
  resolve identity again.
- [x] Update the `permissions-rbac` skill. It still describes `AuthContext`,
  `PrincipalService.context_facts`, and `_context`.

**Boundary:** M10 finishes the dual identity representation. Full tenant-door
peel and the Q5 full-coverage inventory stay out of this milestone.

### M11: Unify sharing decisions

**Status:** planned. No production move yet.
**Goal:** every share, unshare, visibility change, and room-membership change
asks `authorize` and enforces the `Decision`. Writes stay in the service that
owns the row. Today’s allow and deny stay.

Sharing is a grant question. It asks whether this principal may change who
reaches this row, for this recipient, at this level. It is not the same
question as opening or editing the row.

**Today vs M11**

| | Today | M11 |
|---|---|---|
| Standard resources | `SharingService` asks `authorize` on the type’s **edit** Action, then writes `resource_grants` | Named `*:share` / `*:share_group` / `*:set_visibility` / `*:unshare` Actions. Policy keeps today’s edit rule |
| Chat | `ConversationShareService` decides owner-only in the service. No engine Action | `conversations:share`, `conversations:share_link`, `conversations:share_list`, `conversations:share_change`, `conversations:share_revoke` |
| Room | `RoomService` decides membership in the service | `rooms:add_members`, `rooms:remove_member`, `rooms:join`, `rooms:leave` |
| Engine call | `authorize(principal, action, target)` | Same three arguments. Compound share facts live on the target |
| Perms | Share reuses edit, or no Perm (chat owner) | No new Perms. Share Actions reuse today’s rule |

**Contract**

- `authorize` keeps `(principal, action, target) -> Decision`. Do not add a
  fourth argument.
- A target names what the decision is about. Operation flags such as
  `generate_link` are a different Action, not a field on one overloaded
  `ShareTarget`.
- Recipient and level stay on the target. “May Pat share C?” is incomplete
  without Sam and `edit`.
- One Action family per act. Chat `edit` and agent `edit` stay different
  levels. The policy refuses a level that type does not allow.
- Who may share stays per type:
  - collection, agent, skill, project, and the other standard types: whoever
    can edit that row, as today;
  - chat: the owner only;
  - room: a room owner adds or removes; anyone admitted may join an open room.
- An edit share on a chat still cannot share that chat onward.
- A project chat still cannot be shared as a chat. Share the project.
- MFA, rate limit, org-membership of the recipient, audit, notification, and
  the grant or share write stay in the service, after `authorize` allows.
- Pass the request `Principal`. Do not decide from `current_user.id` alone.
- Keep today’s 403 / 404 wording at the call site. The engine returns
  `Decision`. The service maps it.

**Targets**

Keep each target small.

| Action | Target facts |
|---|---|
| `*:share` | row, `shared_with`, `permission` |
| `*:share_group` | row, `group_id`, `permission` |
| `conversations:share_link` | chat row, `permission` |
| `*:set_visibility` | row, `visibility` |
| `*:unshare` / `*:unshare_group` | row, recipient |
| `conversations:share_list` / `conversations:share_change` | chat row; change also carries share id and new `permission` |
| `conversations:share_revoke` | share row. Policy: owner or recipient |
| `rooms:add_members` | room row, `user_ids` |
| `rooms:remove_member` / `rooms:join` / `rooms:leave` | room row, and the person when the act names one |

`ConversationTarget.reader_id` stays the person whose open or write is asked.
Do not put Sam there for a share.

**Examples that must keep today’s answers**

| Question | Today |
|---|---|
| Pat owns chat C. May Pat share C with Sam at edit? | Yes, if Sam is in the org and the other grant checks pass |
| Sam holds an edit share on C. May Sam share C with Kim? | No |
| Pat may edit KB K. May Pat share K with Sam at edit? | Yes |
| Sam holds a view grant on K. May Sam share K? | No |
| Pat owns a project chat. May Pat share that chat? | No. Share the project |
| May Sam write in C after an edit share? | Yes. That is `conversations:edit`, which reads the share |

**Out of scope**

- Merging `conversation_shares` into `resource_grants`.
- Making a chat, room, run, workspace, or memory claim a standard
  `OwnedResource`.
- Independent grants on child rows (KB documents, chat files, table views).
  Those still follow the parent.
- Personal rows (own memory, coding account, API key, dashboard layout).
- Memory “share”, which copies a claim into a wider scope.
- New Perms, and any change to who may share or what a share lets the
  recipient do.
- Peeling `get_active_organization`.

**Order of work**

Each slice lands the named Action, the policy, the call-site `authorize`, and
tests that pin today’s answers. Do not add the Actions without moving the
call sites.

1. **Chat person share.** `conversations:share` on
   `ConversationShareService.share_conversation` for a person recipient.
   Keep owner-only, project-chat refusal, and quoted-room membership.
2. **Chat link, list, change, revoke.** Separate Actions. Revoke stays
   owner or recipient.
3. **Standard resource share.** Replace `SharingService._require_edit` with
   `authorize` on `*:share` / `*:share_group` / `*:set_visibility` /
   `*:unshare`. Policy remains today’s edit rule. Keep artifact and secret
   guards, including deferred page-share requests and `edit_data` confirm.
4. **Rooms.** Membership Actions on `RoomService`. Do not reuse chat share
   targets.
5. **Mentions and other callers** that already call `share_conversation` or
   `SharingService.share` inherit the engine check. Do not add a second rule
   at those call sites.

**Before starting**

- Keep M11 behavior-preserving. If a move would change allow or deny, stop
  and ask.
- Read `permissions-rbac` and `authz-engine-migration`.
- Pin characterization cases for the examples above before the first call
  site moves.

**Exit checklist**

- [ ] Chat person share, link, list, change, and revoke ask `authorize` and
  enforce `Decision`. Owner-only and revoke rules match today.
- [ ] Standard resource share, group share, visibility, and unshare ask
  named share Actions. Who may share still matches today’s edit rule.
- [ ] Room add, remove, join, and leave ask named room Actions. Membership
  rules match today.
- [ ] No new Perms. No `conversation_shares` / `resource_grants` merge.
- [ ] Call sites pass `Principal`. Conversation share no longer decides from
  `user_id` alone.
- [ ] Tests cover the examples in this milestone, including “edit share
  cannot share onward” and “project chat is refused”.
- [ ] `docs/permissions.md` and the `permissions-rbac` skill describe share
  as an engine Action.

**Boundary:** M11 unifies the share **decision**. It does not unify share
storage, conversation open/list reaches, or the organization door.

### The M0 matrices and mutation sweep across milestones

The matrices remain the public behaviour contract. They call real routes,
services, sockets or workers — not the engine's private helpers.

- Every case stores principal, action and an outcome word. Change `expected`
  only when a fix intentionally changes behaviour, in the same PR as the code.
- Re-point `entry_point`, `evidence` and `meta.commit` whenever a milestone
  moves the code they name.
- Mutation sweep (`scripts/authz_mutation_sweep.py`): after a pure move, `compare`
  against the previous stage must show identical outcomes and catching cases
  (M1 reference: `before-m1.json` / `after-m1.json`, 18 mutations, 1006 baseline
  tests). After an intentional fix, update the baseline and keep a control case.
- Once a rule lives in the engine, the sweep breaks that policy, not the old
  constructor or service `if`.
- Harness touch points: M1 (constructor imports — done), M2 (PLT-072/073 and
  direct-batch entry — done), M3 (KB list/row equivalence), M4 (live vs deferred
  credential cases), M5 (decision-on-context assertions → engine), M6 (thin
  readers → engine; dual-path bypass gone),
  M7 (list/`filter_query` parity; Q5 tenant/admission via F5, 2026-12-16),
  M8 (row/list/batch parity with the three legacy definitions absent),
  M9 (list paths without `see_all` / reach-`shared_ids`; product `Select` +
  `filter_query` only), M10 (one principal per identity boundary, metadata
  preserved, `context_facts` gone), M11 (share / unshare / visibility / room
  membership ask named Actions; today’s allow and deny stay).
- Facts need their own unit tests per origin method; matrices keep covering the
  user-visible path.

---

## 7. Cross-cutting rules

- Follow `AGENTS.md`:
  - routes call services, services call repositories;
  - domain exceptions;
  - the 100% coverage gate;
  - **no speculative abstractions**: every milestone must migrate real call sites,
    not only add a layer.
- Read the `permissions-rbac` skill before each milestone (current
  `require` / `resolve_access` / `visible_resource_ids` shapes).
- For **M7–M9** (and any type moving onto the engine): read
  `.claude/skills/authz-engine-migration/` — per-type order
  `authorize` → `filter_query` → `accessible_ids`; do not big-bang all
  rows before lists. M9 finishes remaining list kwargs onto `filter_query`.
- Keep the AGENTS.md rule: `require(...)` on collection routes, per-resource checks via
  the service; a role gate must not reject grant-allowed access.
- Update `docs/permissions.md` in the same PR as the behavior or structure change.
- M0 and M1 were behavior-preserving. M2 changed behaviour on purpose for the
  knowledge-gap half of F-102 (extract first, fix second). M3 is mostly
  behavior-preserving with shadow mode. M4/M5 change behaviour only in finding
  fix PRs, each flipping its matrix cases, separate from pure moves.
- Rules leave constructors and services only once the engine holds them.
  Keep early admission until every data access is covered (§9 question 5).
  In M10 the entry point must enforce that gate before passing the resolved
  `Principal` downstream; constructing facts alone does not imply admission.
- Product note: deployment-admin personal-data limits are frozen as **Q2-as-today**
  (§9 question 2); change them only with explicit matrix updates.

## 8. Value vs. cost

**Value:**
- fix-once rules (see bugs #640, #696, #788, #1028);
- answerable "who can do X to Y" for security reviews and support;
- consistent 403/404 (fewer existence leaks);
- cheaper and safer new resource types and agent/workflow features;
- matrix-style tests;
- a path to custom roles (Phase 2), "why can't I" explanations, or an external policy
  engine.

**Cost and risk:**
- large surface (71 construction sites, ~190 `resolve_access` calls, ~500 manual raises);
- regressions in security-critical code;
- SQL filtering becomes harder once forbid rules exist;
- some rules (approvals, page consent) will move but not become simpler.

**Recommendation:** M0–M3 are done. M4 is snapshotted; finish its remaining exit
on the m4 worktree. M5 domain backlog is complete. M6 unifies readers and
bypass handling. **M7** shipped `filter_query` and closed Q5. **M8** deleted the
three legacy helpers (2026-12-17); merge still needs the full verification pass
above. **M9** (2026-12-21) retired authz list-reach kwargs; repositories no longer
take `see_all` / reach-`shared_ids`. **M10** will replace the dual identity
representation with one facts-only `Principal` resolved at the entry point.
**M11** will put share, unshare, visibility, and room membership on named
engine Actions, without changing today’s allow or deny.

## 9. Open questions

1. Should forbid rules be allowed in list filtering, or only in single-row decisions
   (with lists post-filtered)?
2. ~~Is "app admin bypasses everything" still wanted for personal data (personal KBs,
   memory)?~~ **Decided 2026-12-16: Q2-as-today** — freeze current surface rules
   (personal KB owner-only; memory person-inspect may use live bypass; act-as/
   consent via `personal_policy` only; app KB read-all / write needs bypass).
   Do not migrate toward the earlier aspirational “admin reads everything.”
3. Should approve and reject become separate permissions in the `Perm` catalog, or stay
   separate actions (`approval:approve` / `approval:reject`) governed only by their
   named policies?
4. Should denial decisions be audited, and at what volume?
5. ~~Does tenant isolation (≈2200 `organization_id` uses) belong in scope?~~
   **Decided 2026-12-16: engine-filter-query** — engine-owned tenant predicate on
   listables (`filter_query` AND tenant; shareables vs collections rules above).
   No Postgres RLS this milestone; repository/product `organization_id` filters
   stay as defense-in-depth. HTTP admission and deferred constructor `org:act`
   **kept** until inventory proves every data access is engine-gated (F5 v1 did not
   remove early `org:act`-only). Row `authorize` on migrated shareables/KB adds
   admission (member or `app_admin_bypass`) with tenant checks.
6. ~~Should the app admin bypass stay a flag that `AuthContext.permissions` turns into
   every permission, or become a named, audited policy in the decision engine?~~
   Decided 2026-12-09: it becomes the named policy `app_admin_bypass` in M5, as part of
   the end state in §1. The engine decides where it applies (personal data,
   organizations the admin is not a member of) and `Decision.reason` shows when it was
   used. Personal-data limits closed as Q2-as-today (§9.2).
7. ~~Is an agent tool in a live web-chat turn eligible for the admin bypass?~~
   **Decided 2026-12-16: Q7-A** — tools never get `app_admin_bypass`; they act as
   the member (role + grants + key ceiling), limited by agent settings.
   Socket/console live may still use bypass via `for_socket_member`.
8. Is admission (`org:act`) the only rule enforced when a context is built, or do
   other principal refusals stay enforced there too once they are policies: a
   revoked key, a departed member's `None`, the publisher's `viewer` fallback? Each
   one enforced only inside later checks has the same exposure as admission (§9
   question 5) until every data access goes through the engine.
