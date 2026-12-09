# AgenticOS – Centralizing Access Control: Analysis and Migration Plan

Status: proposal · Date: 2026-12-03 · Target repo: `agenticos` (backend: `backend/app`)

All numbers below are approximate `grep` counts over `backend/app` (tests excluded),
taken on 2026-12-03. They indicate scale, not exact totals. Re-check them before
acting on them.

---

## 1. Goal

Have **one place** that answers two questions for every kind of actor in the platform
(people, API keys, MCP clients, agent runs, workflow runs, routines/triggers, public
widgets, chat channels, system jobs):

1. **Who is acting, and with whose authority?** (principal resolution)
2. **May this principal perform this action on this resource?** (authorization decision)

Call sites should *ask a question and get an answer*, not assemble the rule themselves
out of helper functions.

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
| Principal constructors | `get_auth_context` (`api/deps.py`), `member_context`, `acting_member`, `decider_context`, `publisher_context`, `agent_context` (`services/access.py`), `job_context` (`services/api_key.py`), `_principal_context` (`services/workflow_execution/dispatcher.py`), `AgentTriggerService._creator_context`, `AuthContext.anonymous` (`core/permissions.py`) | build `AuthContext` for each origin |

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
            │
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
| `from_request` | the `AuthContext(` in `get_auth_context`, `get_path_org_context` | resolved user + membership + org (not `Request`) | signed-in person | key scopes ∩ current role |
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

**The fact comes in from outside, and the rule lives inside the principal service.**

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
can become a named policy (`app_admin_bypass`, §9 question 6): the principal then only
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
| M5 | Optionally move the bypass into a named policy (`app_admin_bypass`); the principal keeps only the facts. |
| M6 | `presence` and the credential become explicit `AuthContext` fields if they are not already. |

Boundaries: `from_request` takes the already-resolved user and membership, so request
state, attribution and MFA stay in `api/deps.py` and the service stays HTTP-free. The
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
that *read* it do not change.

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

---

## 6. Milestones

Principle: **behavior-preserving steps first, then migrations; bug fixes always in
separate PRs.** Each milestone is independently deployable and ends with a guard test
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
  `agent_context`'s `grants` has no caller that passes any. Re-run the sweep on the
  M1 branch before and after the move.
- Only `PrincipalService` is exported from `app.services.authz`.
- Split into stacked PRs if the diff is too large to review (≈90 callers, ≈50 test
  files, some patching by module path): the `access.py` origins first, then
  `job_context`, then the trigger fire, workflow dispatch and request core.
- Add a unit test per origin covering its refusal paths (not a member, deactivated,
  departed publisher, revoked key, missing user, an app admin's key with and without
  `deployment:admin`), the module in the coverage and `ty`
  include lists, and a guard test that the moved constructors are defined only in
  `services/authz/` (the `AuthContext(` allowlist stays M2's).
- Update the constructor names in `docs/permissions.md` (and its translations), the
  `permissions-rbac` skill and `equivalent_constructor` in the M0
  `construction_sites.yaml`.
- **Done when:** the M0 matrices pass with no change to their YAML, there are zero
  behavior diffs, and every caller of the moved constructors goes through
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
- **Done when:** only `services/authz/principals.py` (plus explicitly justified exceptions) constructs
  `AuthContext`, and M0 is green.

### M3: `Decision` alongside `bool`
- Implement `authorize()` returning `Decision`; `resolve_access` becomes
  `authorize(...).allowed`.
- Add an enforcement helper (e.g. `ensure_access`) that maps `Decision` to
  `AuthorizationError` / `NotFoundError`.
- Optionally log denials with `reason`.
- `Decision.reason` names the app admin bypass when it was why a check passed.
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
- Optionally move the app admin bypass into a named policy (`app_admin_bypass`, §9
  question 6); the principal keeps only the facts (`is_app_admin`, presence).
- **Done when:** matrices for these flows pass (e.g. the table in §4.2).

### M6 (optional): reshape `AuthContext`
- Explicit fields `subject`, `actor`, `credential`, `presence`, `constraints`, `impersonator`. Keep
  the old flags as compatibility properties.
- Migrate readers gradually, or not at all.
- Do this only if M2/M5 show that the flat flags cause real problems. It touches
  ~279 files and affects attribution, audit, budgets and data routing, not only
  authorization.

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
- M0–M3 are behavior-preserving (low risk). Real risk starts at M4, hence shadow mode.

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

**Recommendation:** do M0 first (days, not weeks). Use its findings, especially the bug
history and the number of non-monotonic and ad-hoc rules, to decide how far past M3 to
go.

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
   repository-level guard or Postgres row-level security as a later milestone.
6. Should the app admin bypass, where it still applies (live surfaces, under the M2 rule),
   stay a flag that `held()` turns into every permission, or become a named, audited
   policy in the decision engine? As a policy, the engine would decide where it applies
   (personal data, organizations the admin is not a member of) and `Decision.reason`
   would show when it was used. The M2 split of fact (presence) and rule (`_bypass`)
   is designed so this move only relocates the rule.
7. Is an agent tool in a live web-chat turn in person? The M2 rule treats a socket
   that checks each message as live, and a chat turn arrives over one. But the tool
   runs whatever the model chose, and the person approved nothing specific. If the
   answer is "unattended", the bypass never applies inside agent runs:
   `for_agent_tool` fixes its presence and the run needs no presence field.
