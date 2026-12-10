# AgenticOS – Centralizing Access Control: Analysis and Migration Plan

Status: proposal · Date: 2026-12-03 · Updated: 2026-12-09 (facts-only principal, every
rule in the decision engine) · Target repo: `agenticos` (backend: `backend/app`)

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

Today decisions live in three places (§3.4). The milestones move them into the engine
step by step; M1 and M2 first gather principal construction into one service, so the
rules it still holds can leave it from one place.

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
- place 1: the refusals in M3; the `is_app_admin` flag is gathered into one rule
  (`_bypass`) in M2 and moves to the engine in M5;
- place 3: M3–M5;
- place 2: moved in M5, its thin leftover methods removed in M6.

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
| `for_agent_tool` | `acting_member` | agent run's identifiers (text) | run's person, current role | `None` → refused if no longer an active member |
| `for_job` | `job_context` | starter + optional API key | starter, narrowed to the key now | key revoked → `AuthenticationError`; no personal memory |
| `for_trigger_fire` | `AgentTriggerService._creator_context` | stored trigger creator | creator | event-fired: memory read-only |
| `for_workflow_dispatch` | the principal part of `_principal_context` | `execution_principal_user_id` | starter | re-checked every node, else `PrincipalRevokedError` |
| `for_public_surface` | `publisher_context` | publisher + chat identity | publisher | missing, departed or deactivated publisher → `viewer` |
| `for_continuation` | `decider_context` | decider of an approval | decider | as their own request would be |
| `for_agent_identity` | `agent_context` | agent + chat identity + explicit grants | the agent itself, no member, no role | reaches only its `agent_grants` plus `use` on its own agent; reads nothing (a stranger on a line that answers as the agent) |
| `system` | – (added in M2 with its first caller) | – | explicit system principal, built on `AuthContext.anonymous` | bootstrap, seed commands |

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
word for word, so M1 changes no behaviour. In M2 they stay in the principal service;
M2's one change to them is the bypass, which it gathers into one rule (`_bypass`) and
fixes (F-102, F-106, F-107, F-646; see "The app admin bypass"). They are not its final
home (§1): from M3 each refusal becomes a named policy in the decision engine, and the
bypass follows in M5. The principal service then only reports the facts the policies
read (member or not, account active or not, publisher departed, key revoked, app
admin, presence). Apart from `_bypass`, M2 adds no rule logic to the principal service.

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
| `for_member`, `for_agent_tool` | `get_active`; otherwise `None` |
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

`for_agent_tool` keeps its own method although today it is `for_member` behind a
parse of the run's text identifiers. It is a distinct origin (a tool acting for the
run's person mid-run), and the parse and the "no person, no context" handling belong
in one place, not in its ≈12 call sites. Its rule is not scheduled to diverge from
`for_member` by itself: an agent tool runs inside whatever run called it, a live chat
turn or an unattended trigger fire, API run or telephone call.

#### The app admin bypass

Today the bypass is one flag. When `is_app_admin` is set, `AuthContext.permissions`
(`core/permissions.py`) grants every permission at `Scope.ALL`, so whoever builds the
context decides whether the bypass applies. `member_context` always carries it, while
it serves both live requests (`approvals.py`, `mcp_app.py`) and deferred work.

Whether the bypass applies depends on two **facts** and one **rule**:

| | What it is | Who knows it |
|---|---|---|
| Fact 1 | The account is an app admin (`users.is_app_admin`, read now) | the principal service, which reads the user row |
| Fact 2 | **Presence**: is the person acting right now through a deployment credential (a session, or a key carrying the deployment-admin scope)? Or is this work nobody is at the keyboard for? | **only the caller**: the request, the socket, the job, the run |
| Rule | The bypass applies only if both hold: app admin **and** present (maintainer decision, 2026-12-04) | should live in **one** place |

Today the rule is scattered: each construction site applies its own version of it,
which is how F-106, F-107 and F-646 arose.

**The fact comes in from outside, and the rule lives inside the principal service
until M5, then in the decision engine** (see "Inside the principal service for now"
below).

1. **A typed presence fact, never an `app_admin` boolean at the call site.** A caller
   states what is true ("I am an unattended job"), not the outcome it wants ("give me
   the bypass"); a boolean would let every caller decide the rule again.
   ```python
   class Presence(StrEnum):
       IN_PERSON = "in_person"    # a request, a socket checking each message, a key with the admin scope
       UNATTENDED = "unattended"  # jobs, fires, workflow steps, resumed runs, phone calls, channel turns
   ```
2. **One private rule in `PrincipalService`.** The API-key rule (the bypass only with
   the deployment-admin OAuth scope) is the same rule: a key is in person only when it
   carries that scope.
   ```python
   def _bypass(self, user: User, presence: Presence) -> bool:
       return user.is_app_admin and presence is Presence.IN_PERSON
   ```
3. **Most origins fix presence themselves, so their callers pass nothing.** A
   parameter exists only where the caller really is the only one who knows.

   | Method | Presence | Today (M0) |
   |---|---|---|
   | `from_request` | in person (always) | carries the flag |
   | `for_api_key` | in person from `authenticate`; unattended from `context_for_key` (`started_earlier=True`, work the key queued earlier) | carries the flag with `deployment:admin` on both paths; the deferred path is F-108 (#3973), pinned by M-WF-064 |
   | `for_job` | unattended (always) | no flag |
   | `for_trigger_fire` | unattended (always) | no flag |
   | `for_workflow_dispatch` | unattended (always) | carries the flag (F-107) |
   | `for_continuation` | unattended (a resumed run) | carries the flag (F-107); also serves a live decision |
   | `for_public_surface` | unattended (always) | no flag |
   | `for_agent_identity` | unattended (no person at all) | no flag |
   | `for_member` | **required argument**: it serves both kinds of caller | carries the flag (F-107 on deferred callers) |
   | `for_agent_tool` | **taken from the run** (point 4) | carries the flag (F-107 on unattended runs) |

4. **A run records its presence when it is admitted.** An agent tool cannot tell
   whether its run is a live chat turn or a trigger fire. The run's context hints at
   it (`fired_as_creator`, `routine_id`, `subject_is_publisher_fallback`), but nothing
   covers an API run or a resumed run cleanly. So the run records presence explicitly
   at admission, as a field on the context carried into `AgentDeps`, and
   `for_agent_tool` reads it. If agent tools are ruled always unattended (§9, question
   7), this field is not needed and `for_agent_tool` fixes presence like the others.

**Inside the principal service for now, the decision engine later.** While the bypass
takes effect in `AuthContext.permissions` from a flag set at construction, whoever
builds the context decides it, and the principal service is the one place that builds
contexts; anywhere else the rule would be decided twice. Once M3–M5 exist, the bypass
becomes a named policy (`app_admin_bypass`, §9 question 6): the principal then only
records facts (`is_app_admin`, presence, the credential), the engine decides where the
bypass applies (for example never for personal data), and `Decision.reason` shows when
it was used. Keeping the fact and the rule apart from M2 onwards is what makes that
move cheap.

How this lands per milestone:

| Milestone | Bypass work |
|---|---|
| M1 | No behaviour change: each method carries the flag exactly as today. All construction goes through one private helper, `_context(..., app_admin=...)`, so M2 changes one place. No `Presence` yet: it would be an unused parameter. |
| M2 | Add `Presence` and `_bypass`; fix presence in each origin as in the table above; give `for_member` the required argument; `_caller` passes presence to `for_api_key` from `started_earlier`, so a worker rebuilding key-started work stops getting the bypass; record presence on the run for `for_agent_tool` (unless §9 question 7 rules agent tools unattended). Fixes F-102, F-106, F-107 and F-646. |
| M3 | `Decision.reason` names the bypass when it was the reason a check passed. |
| M5 | Move the bypass into a named policy (`app_admin_bypass`); `AuthContext.permissions` stops applying it, and the principal keeps only the facts. |
| M6 | `presence` and the credential become explicit `AuthContext` fields if they are not already. |

Boundaries: `from_request` takes the already-resolved user and membership, so request
state, attribution and MFA stay in `api/deps.py` and the service stays HTTP-free.
What stays in `get_auth_context` / `get_path_org_context`: the API-key early return
(`caller.context`), reading the membership (`_membership_read` reuses the one
`get_active_organization` stored on `request.state`), the MFA check, run after
`from_request` so a non-member still gets 404 before any MFA question, and
`_attributed`. `get_path_org_context`'s 404 for a key whose organization is not the
path's is also a rule ("a key acts only in its own organization"); it stays in
`deps.py` in M1 and is an M2 candidate. The
workflow dispatcher keeps its `workflows:run` / `workflows:edit` re-check; only "who is
acting" moves, "what may they do" is M3 onwards.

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
that *read* it do not change in M1–M5. M6 reshapes it in place into facts only (§1).

### [B] Decision engine

Public functions:
```python
authorize(principal, action, resource, context=None) -> Decision   # single row
filter_query(principal, action, query) -> Select                   # lists (today: visible_resource_ids)
accessible_ids(principal, action, resources) -> set[UUID]          # UI flags (today: accessible_ids)
```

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
  differences included (F-102, F-106, F-107 and F-646 stay as they are; they are
  fixed in M2).
- Today's refusals move with their constructors and stay in the principal service
  for now, including `from_request`'s non-member 404 (see [A], "Today's refusals, and
  where they go"). They leave it from M3.
- App admin bypass: no behaviour change. Every method carries `is_app_admin` exactly
  as its old constructor did, through one private helper `_context(..., app_admin=...)`
  so M2 changes one place. No `Presence` yet (see [A], "The app admin bypass").
- Delete the old functions and switch their callers (≈90 calls) to the service. No
  aliases: two names for one rule is how #640 happened. A delegating facade with no
  callers would be the speculative abstraction §7 rules out.
- Not moved in M1, all M2: the 71 raw `AuthContext(` sites, the per-service private
  wrappers that build or forward a principal (`ConversationService._member_ctx`,
  `KnowledgeGapService.acting_as`, `conversation_environment_policy.current_actor`,
  `channels/prompts.linked_member` and similar).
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
  `services/authz/` (the `AuthContext(` allowlist stays M2's).
- Update the constructor names in `docs/permissions.md` (and its translations), the
  `permissions-rbac` skill and `equivalent_constructor` in the M0
  `construction_sites.yaml`.
- **Done when:** the M0 matrices pass with no change to any case's `principal` or
  `expected`, the refs above are re-pointed and the inventory check passes, there are
  zero behavior diffs, and every caller of the moved constructors goes through
  `PrincipalService`.

### M2: Migrate construction sites
- One PR per area: routines/triggers → channels/voice → workflows → proactive → commands.
- For each site: document an intentional difference, or open an issue with a regression
  test for a suspicious one.
- Add a grep guard test with an **allowlist** of files allowed to call `AuthContext(`.
  The allowlist shrinks with every PR. Precedent: `test_publisher_standing.py` already
  pins `subject_is_publisher_fallback` assignment sites by grep.
- Sites take their principal, they do not assemble it (maintainer decision, 2026-12-04):
  - A live surface (an HTTP request, or a socket re-checking on each message) re-resolves
    the authenticated principal from its own credential and carries what it holds,
    `is_app_admin` included, exactly as `get_auth_context` does.
  - Work with no person acting at that moment (jobs, trigger and exposure fires,
    workflow steps, resumed runs, scheduled checks, telephone calls) re-reads the stored
    person's current membership and runs with their member role, never the app admin
    bypass. A request that would queue such work checks the permission without the
    bypass and refuses at once rather than failing later.
  - A channel turn (a linked chat sender, a chat approval button) counts as such work:
    its person is identified by a linked chat account, not a deployment session or key,
    and the bypass is held to account through a signed-in admin.
  - M0 records the sites that break either rule: F-106 (a live socket without the
    flag), F-107 (deferred work with it), F-646 (deferred work without it and no
    comment) and F-102 (accepted, then refused).
- Implement the rule above once, in the principal service (see [A], "The app admin
  bypass"): add `Presence` and `_bypass`, fix presence in each origin, make it a
  required argument of `for_member`, pass it from `_caller` to `for_api_key`
  (`started_earlier=True` is unattended), and record it on the run at admission for
  `for_agent_tool` (unless §9 question 7 rules agent tools unattended). Each change
  flips the matching `suspicious` matrix cases in the same PR.
- No new refusal logic goes into the principal service. Where a site needs a new
  rule, write it so it can become a policy in M3 (a fact on the context, the refusal
  beside it), not a new branch inside a constructor.
- Decide whether `get_path_org_context`'s key/path organization mismatch moves into
  `for_api_key` or waits for `org:act` in M3.
- **Done when:** only `services/authz/principals.py` (plus explicitly justified exceptions) constructs
  `AuthContext`, and M0 is green.

### M3: `Decision` alongside `bool`
- Implement `authorize()` returning `Decision`; `resolve_access` becomes
  `authorize(...).allowed`.
- Add an enforcement helper (e.g. `ensure_access`) that maps `Decision` to
  `AuthorizationError` / `NotFoundError`.
- Optionally log denials with `reason`.
- `Decision.reason` names the app admin bypass when it was why a check passed.
- Admission becomes the first named policy, `org:act` (see [A], "Today's refusals,
  and where they go"). The principal service collects the facts, then calls
  `authorize(principal, "org:act", org)` before it returns a context, and refuses
  there. The policy sets `hide_existence`, so a refused non-member still gets 404.
  Today's other principal refusals (`None` for a departed member, a revoked key, the
  publisher fallback) follow as policies over facts the principal reports. Decide
  here whether the API-key issuer check in `_caller` becomes part of `org:act`. This
  moves §3.4 place 1's refusals; the bypass flag leaves place 1 in M5.
- **Done when:** an equivalence test shows `resolve_access` and `authorize().allowed`
  agree across the whole M0 matrix.

### M4: Named policies for shareable resources
- Introduce the policy registry. Shareable resource types get the default
  `max(role scope, grant)` policy.
- Move the type-specific `if` branches out of `resolve_access` into named policies,
  with forbid support.
- Migrate manual ownership checks (e.g. `writable_kb`) service by service.
- **Shadow mode:** compute old and new decisions side by side, log mismatches, switch
  over only when there are none.
- **Done when:** M0 is unchanged, there are no shadow mismatches, and the grep metric
  of manual checks is going down.

### M5: Other resource types and their named policies
- Add the non-shareable resource types to the registry: parked call, membership,
  API key, consent, organization.
- Move their rules into named policies: approvals (`may_approve`, `may_decide` →
  `approval:approve` / `approval:reject`), consents (`acts_in_person`,
  `personal:consent`, `may_delegate_personal_mcp`), page data consent,
  `assignable_roles` (→ `member:change_role`).
- Make authentication context (credential type, impersonator) an explicit decision
  input instead of a side read of `current_impersonator()`.
- Move the app admin bypass into a named policy (`app_admin_bypass`, §9 question 6);
  the principal keeps only the facts (`is_app_admin`, presence).
- Move the decisions on `AuthContext` (§3.4 place 2) into the engine, as in §5 [B]
  "What the engine takes over from `AuthContext`": `permissions`, `has`, `scope_for`,
  `key_allows`, `acts_in_person`, `may_delegate_personal_mcp`. Each stays as a thin
  method calling the engine until M6.
- Matrix harness spots that read a decision off the context rather than ask the
  engine change here, without changing the YAML: `ctx.has(Perm.AGENTS_RUN)` as a
  setup check (`test_authz_matrix_api_keys.py`), and assertions that the publisher
  fallback gives `role == viewer` or that a key context carries `is_app_admin`
  (`test_authz_matrix_routines.py`, `test_authz_matrix_channels_widgets.py`,
  `test_authz_matrix_workflows.py`). They assert the fact on the context and the
  outcome through the engine.
- **Done when:** matrices for these flows pass (e.g. the table in §4.2).

### M6: reshape `AuthContext` into facts only
- Required: it completes the end state in §1. `AuthContext` keeps only facts.
- Reshape in place, not a new type: explicit fields `subject`, `actor`, `credential`,
  `presence`, `constraints`, `impersonator`, membership and role, `is_app_admin`. Keep
  the old flags as compatibility properties, so the ~279 readers can migrate
  gradually; a new type would make every reader change at once.
- Remove the thin decision methods M5 left on `AuthContext` once nothing reads them.
  `subject_id` is not one of them: it stays (see §5 [B], "What the engine takes over
  from `AuthContext`").
- It affects attribution, audit, budgets and data routing, not only authorization:
  the facts they read stay, only their names may change.
- Matrix harness: only the spots that build variant contexts with
  `dataclasses.replace(ctx, ...)` (`test_authz_matrix_agents.py`,
  `test_authz_matrix_routines.py`) or read a renamed field change. They build the
  context through the principal service instead.
- **Done when:** `AuthContext` has no decision methods and M0 is green.

### The M0 matrices across milestones

The matrices check that a decision stays the same, whichever component makes it:
- Every case stores principal, action and an outcome word (`allowed`, `not_found`,
  `authorization_error`, …). No case's `principal` or `expected` names a constructor
  or an `AuthContext` field, so those change only when a fix changes behaviour. The
  refs that point at code (`entry_point`, `evidence`, `meta.commit`) are re-pointed
  whenever a milestone moves the code they name, as M1 does.
- The harness builds principals through production code (`get_auth_context`, real
  key authentication, real HTTP calls), never as a hand-assembled `AuthContext`, so
  it follows the code when construction moves.
- The harness changes in three places: M1 (imports and one patch of moved
  constructors), M5 (spots that read a decision off the context), M6 (variant
  contexts and renamed fields). The steps above list them.
- The mutation sweep follows each rule as it moves: once a rule is a policy, the
  sweep breaks the policy, not the constructor, to show the matrices still pin it.
- New outcome words may be needed when `Decision.requires` (approval, step-up,
  consent) reaches a case in M5.
- Facts need their own tests: M1's unit test per origin becomes a test that each
  origin reports the right facts.

---

## 7. Cross-cutting rules

- Follow `AGENTS.md`:
  - routes call services, services call repositories;
  - domain exceptions;
  - the 100% coverage gate;
  - **no speculative abstractions**: every milestone must migrate real call sites,
    not only add a layer.
- Read the `permissions-rbac` skill before each milestone.
- Keep the AGENTS.md rule: `require(...)` on collection routes, per-resource checks via
  the service; a role gate must not reject grant-allowed access.
- Update `docs/permissions.md` in the same PR as the behavior or structure change.
- M0, M1 and M3 are behavior-preserving (low risk). M2 changes behaviour on purpose:
  it fixes F-102, F-106, F-107 and F-646, each in its own PR, separate from the PRs
  that only move construction sites, and each flips its matrix cases. Real risk
  starts at M4, hence shadow mode.
- Rules leave the principal service only once the engine can hold them (M3 onwards),
  and admission stays enforced when a context is built until every data access goes
  through the engine (§9 question 5). Until then holding an `AuthContext` keeps
  meaning "admitted to this organization".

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

**Recommendation:** do M0 first (days, not weeks). Its findings (the bug history and
the number of non-monotonic and ad-hoc rules) set the order and pace of the later
milestones. The target is the end state in §1, which needs M6: a facts-only principal
and every rule in the engine (decided 2026-12-09).

## 9. Open questions

1. Should forbid rules be allowed in list filtering, or only in single-row decisions
   (with lists post-filtered)?
2. Is "app admin bypasses everything" still wanted for personal data (personal KBs,
   memory)? Today it is already refused there.
3. Should approve and reject become separate permissions in the `Perm` catalog, or stay
   separate actions (`approval:approve` / `approval:reject`) governed only by their
   named policies?
4. Should denial decisions be audited, and at what volume?
5. Does tenant isolation (≈2200 `organization_id` uses) belong in scope? For example, a
   repository-level guard or Postgres row-level security as a later milestone. This
   also decides when the early `org:act` call ([A], "Today's refusals, and where they
   go") can go: only once every data access goes through the engine.
6. ~~Should the app admin bypass stay a flag that `AuthContext.permissions` turns into
   every permission, or become a named, audited policy in the decision engine?~~
   Decided 2026-12-09: it becomes the named policy `app_admin_bypass` in M5, as part of
   the end state in §1. The engine decides where it applies (personal data,
   organizations the admin is not a member of) and `Decision.reason` shows when it was
   used. Still open: those limits.
7. Is an agent tool in a live web-chat turn in person? The M2 rule treats a socket
   that checks each message as live, and a chat turn arrives over one. But the tool
   runs whatever the model chose, and the person approved nothing specific. If the
   answer is "unattended", the bypass never applies inside agent runs:
   `for_agent_tool` fixes its presence and the run needs no presence field.
8. Is admission (`org:act`) the only rule enforced when a context is built, or do
   other principal refusals stay enforced there too once they are policies: a
   revoked key, a departed member's `None`, the publisher's `viewer` fallback? Each
   one enforced only inside later checks has the same exposure as admission (§9
   question 5) until every data access goes through the engine.
