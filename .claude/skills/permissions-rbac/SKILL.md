---
name: permissions-rbac
description: Gate a route or a service on who may do it — add a permission, wire a role, decide between require() and AuthorizationService.authorize, share a resource with a grant, or debug "this user can see something they should not" and "a Viewer with an edit grant is being refused". Use for any authorization work, any new org-scoped route, and any review of one.
---

# Permissions

Read `docs/permissions.md` for the model and `docs/reference/permissions.md` for
the generated catalog. `.claude/rules/exceptions-security.md` has the code shapes.

Permissions are defined in `app/core/permissions.py`. Roles are composed from
them. Call sites check permissions, never role names.

## Where the gate goes

A route with no `{id}` acts on the type as a whole: list, create, or a catalog.
Put `require(...)` on that route. There is no single row whose grant could
change the answer.

A route with `{id}` acts on one row. Leave the route ungated. The service loads
the row and calls `AuthorizationService.authorize`, which can see a grant on
that row.

| Route | Gate |
|---|---|
| `GET /agents`, `POST /agents` | `require(Perm.AGENTS_VIEW)` / `require(Perm.AGENTS_CREATE)` |
| `GET /agents/{id}`, `PATCH /agents/{id}` | Service calls `authorize` |

`require(...)` on a `{id}` route refuses a Viewer who holds an `edit` grant on
that row, because the route never looks at the grant.
`tests/api/test_platform_routes.py` enforces both halves.

## Calls

```python
@router.post("", dependencies=[Depends(require(Perm.AGENTS_CREATE))])
async def create_agent(ctx: Auth, service: AgentSvc) -> Any: ...

decision = await AuthorizationService(self.db).authorize(
    ctx,
    Action.AGENTS_EDIT,
    AgentTarget(agent_id=agent.id, row=agent),
)
if not decision.allowed:
    raise AuthorizationError(message="...")
```

| Need | Call |
|---|---|
| Collection permission | `require(Perm.…)` or `require_any(…)` |
| One row | `AuthorizationService.authorize(principal, action, target)` |
| Listing | `AuthorizationService.filter_query(principal, action, query)` before count/pagination |
| UI flags for loaded rows | `AuthorizationService.accessible_ids(principal, action, resources)` |
| Does this principal hold a permission | `PrincipalService.holds(ctx, perm)` |
| Shareable `(perm, row)` → `(Action, Target)` | `action_and_target(resource_type.key, row, perm)` |

`Auth` is `Principal`. Pass that principal through the flow.

## Who acts

Request and API-key callers arrive as `Auth`. Outside a request, resolve with
`PrincipalService(db)` (`from app.services.authz import PrincipalService`):

- `from_request`, `for_api_key`
- `for_member`, `for_agent_tool`, `for_job`
- `for_trigger_fire`, `for_workflow_dispatch`
- `for_public_surface`, `for_continuation`, `for_agent_identity`

Each method reads current account, membership, and role. A new identity origin
is a new method on `PrincipalService`.

## Layers

1. **`users.is_app_admin`** — deployment admin. Gate with `CurrentAppAdmin`.
   Grant or revoke with `uv run agenticos cmd create-app-admin <email> [--revoke]`.
2. **Organization role** — `owner`, `admin`, `builder`, `operator`, `member`,
   `viewer` in `ROLE_PERMS`, or a custom role (`CUSTOM_ROLE` + `custom_role_id`,
   permissions on `Principal.role_perms`). See `references/catalog.md`.
3. **Visibility and grants** — a grant on one row, to a person or a group.
   Effective access is `max(role scope, grant on this resource)`.

`CurrentUser` is the signed-in `User`. Org-scoped work uses `Auth` plus a
permission.

Resource permissions carry a `Scope`: `none`, `own`, `shared`, `team`, `all`.

Capability scopes (`knowledge:read`, `web:read`, `code:execute`) are what an
organization allows its agents to do. See the `agent-capability` skill.

## Adding a permission

1. Add it to `Perm` in `app/core/permissions.py`.
2. Add it to every role in `ROLE_PERMS` that should hold it, with a `Scope` if
   it is in `RESOURCE_PERMS`.
3. Gate routes with no `{id}` using `require`. Hand `{id}` decisions to
   `authorize`.
4. Test the refusal, including cross-tenant.
5. The frontend reads the effective permission set. Check what it hides.

Create is its own permission (`agents:create`, …). Gate adding a row on create,
not on edit.

## Share

`SharingService.share` and `share_with_group` call `authorize` on the type's
edit Action, then write `resource_grants`. Chat share stays owner-only in
`ConversationShareService`. Room membership is decided in `RoomService`.

## Deployment MCP

`DEPLOYMENT_ADMIN_SCOPE` (`deployment:admin`) is outside `Perm`. Global MCP
authority needs that OAuth grant and the issuer's live `is_app_admin` flag.
Keep deployment routes behind `require_deployment_mcp_scope` and
`CurrentAppAdmin`. `change_deployment` stays out of in-process toolsets.

## Agent discovery and configuration

`agents:view` is public metadata (`GET /agents/{id}/card`). Specs, versions,
exports, and bindings need `agents:configuration`. A `use_only` grant is chat
without configuration. `read` and `use` keep their meaning.

## Always test

- Tenant isolation, including when the caller owns the row
- A Viewer with an `edit` grant edits that row and nothing else
- A principal with no `user_id` (API key, embed, channel)
- An agent principal (`Principal.agent_grants`)

## Depth

`references/catalog.md` — catalog, scopes, custom roles, and the engine calls.
