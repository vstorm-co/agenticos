---
name: permissions-rbac
description: Gate a route or a service on who may do it — add a permission, wire a role, decide between require() and AuthorizationService.authorize, share a resource with a grant, or debug "this user can see something they should not" and "a Viewer with an edit grant is being refused". Use for any authorization work, any new org-scoped route, and any review of one. There is no UserRole, RoleChecker or CurrentAdmin in this project.
---

# Permissions — three layers, and one rule people get wrong

**Read `docs/permissions.md`** for the model and `docs/reference/permissions.md`
for the generated catalog. `.claude/rules/exceptions-security.md` has the code
shapes. This file is what to do and what not to.

Permissions are defined in code; roles are composed from them. **Call sites check
permissions, never role names**, so adding or re-shaping a role never means
editing an endpoint.

## The rule that gets broken

> `require(...)` gates belong on **collection** routes, not per-resource ones.

| Route shape | Gate |
|---|---|
| `GET /agents`, `POST /agents`, `GET /agents/capabilities` | `dependencies=[Depends(require(Perm.AGENTS_EDIT))]` |
| `GET/PATCH/DELETE /agents/{id}`, `POST /agents/{id}/publish` | **No route gate.** The service calls `AuthorizationService.authorize` |

A role gate cannot see the grants on a row. Put one on a per-resource route and it
refuses a Viewer holding an explicit `edit` grant *before* `authorize` ever
widens their access — which directly contradicts the platform's own promise that a
grant widens what a role allows and never narrows it.

`tests/api/test_platform_routes.py` enforces both halves. If it fails after you
added a gate, the gate is the bug.

## The two calls

```python
# Collection route — a permission, as a route dependency.
@router.post("", dependencies=[Depends(require(Perm.AGENTS_EDIT))])
async def create_agent(ctx: Auth, service: AgentSvc) -> Any: ...

# One row — in the service, never as a route gate.
decision = await AuthorizationService(self.db).authorize(
    ctx,
    Action.AGENTS_EDIT,
    AgentTarget(agent_id=agent.id, row=agent),
)
if not decision.allowed:
    raise AuthorizationError(message="...")
```

Listings use `AuthorizationService.filter_query` on the product `Select` before
count/pagination (M9: no repo `see_all` / reach-`shared_ids`). Per-row UI flags
use `AuthorizationService.accessible_ids`. See `docs/permissions.md` and the
`authz-engine-migration` skill.

## The three layers

1. **`users.is_app_admin`** — the deployment superadmin. `CurrentAppAdmin`.
   `uv run agenticos cmd create-app-admin <email> [--revoke]`.
2. **The organization role** — `owner`, `admin`, `builder`, `operator`, `member`,
   `viewer`, composed from permissions in `app/core/permissions.py` - or an
   organization's own **custom role** (`custom` + `custom_role_id`), whose
   permissions travel as `role_perms`. See `references/catalog.md#custom-roles`.
3. **Visibility and grants** — a grant on one row, to a person or to a group
   (`docs/directory.md#groups`). `effective = max(role scope,
   grant on this resource)`.

Capability **scopes** (`knowledge:read`, `web:read`, `code:execute`) are a separate
axis, not a fourth layer: they are what an *organization* allows its agents to do,
checked when an agent is assembled rather than per request. See the
`agent-capability` skill.

Resource permissions carry a `Scope`: `none`, `own`, `shared`, `all`. It answers the
question a role cannot — not "may this role touch agents?" but *which* agents.

## What does not exist

`UserRole`, `User.has_role()`, `RoleChecker`, `CurrentAdmin`, `CurrentSuperuser`.
The `users.role` column was dropped before the migration chain was squashed, so
there is no revision to point at: `0001_baseline` simply creates `users` without
it. Do not reintroduce any of
them, and do not add `--role` to a CLI command. Authority inside an organization is
a membership row plus this catalog.

Only two user aliases exist: `CurrentUser` and `CurrentAppAdmin`. Anything
org-scoped goes through `Auth` (`Principal`) plus a permission.

## Who acts: `PrincipalService`

Outside a request, take the context from `PrincipalService(db)`
(`from app.services.authz import PrincipalService`), the method for your identity
origin: `for_member`, `for_agent_tool`, `for_job`, `for_trigger_fire`,
`for_workflow_dispatch`, `for_public_surface`, `for_continuation`,
`for_agent_identity` (requests and keys use `from_request` and `for_api_key` through
`Auth`). Each reads current state - active account, active membership, current role -
and reports those facts. Admission is `org:act` on the engine; the service maps a
refuse back to today's 404, `None`, or `PrincipalRevokedError`. Do not read a
membership and build `Principal(...)` yourself; a new origin is a new method there.
See `docs/plans/authz/AGENTICOS_AUTHZ_CENTRALIZATION_PLAN.md`, §5 [A].

## Adding a permission

1. Add to `Perm` in `app/core/permissions.py`.
2. Add it to every role in the matrix that should have it — with a `Scope` if it is a
   resource permission.
3. Gate the collection routes; hand per-resource decisions to a service.
4. Test the **refusal**, and test it cross-tenant. Most of this platform's value is
   in what it refuses.
5. The frontend reads the effective permission set — check what it hides, and add an
   integration test that a button is actually gone (see the `frontend-feature` and
   `e2e-tests` skills).

## Always test

- **Tenant isolation** — unreachable from another organization *including when the
  caller owns the row*.
- **A grant widening, not promoting** — a Viewer with an `edit` grant on one agent
  edits that agent and nothing else.
- **A context with no subject** — API key, embed session, channel run. See
  `docs/permissions.md#contexts-with-no-subject`.
- **The agent principal** — a public-line WhatsApp stranger runs as the agent: no
  role, only the spec's grants (`Principal.agent_grants`). Reads act as the agent;
  an approved table write acts as its decider. See
  `docs/permissions.md#a-surface-with-nobody-in-front-of-it`.

## Depth

`references/catalog.md` — the permission list, the role matrix, and how
`AuthorizationService.authorize` decides.


## External deployment administration

`DEPLOYMENT_ADMIN_SCOPE` is deliberately outside `Perm` and all organization
presets. Effective global MCP authority requires an external OAuth grant carrying
`deployment:admin` and the live issuer's app-admin flag. Only the consent screen's
separate opt-in may grant it. Internal run keys and routines never inherit it;
`change_deployment` is filtered out of in-process toolsets. Keep deployment routes
behind `require_deployment_mcp_scope` as well as their existing application-admin
checks. Test role demotion, an app admin without consent and ordinary/internal keys.


## Agent discovery versus configuration

`agents:view` discovers public agent metadata. Read specs, versions, exports and
binding relationships with `agents:configuration`, through the registry service.
A new `use_only` grant gives chat without configuration; existing `read` and
`use` grants retain their meaning. Do not infer configuration access from
`agents:run` or `runs:view`: raw run manifests need configuration redaction too.
The complete contract is `docs/permissions.md#agent-profiles-and-configuration`.
