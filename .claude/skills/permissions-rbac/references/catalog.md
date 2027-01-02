# Catalog and engine calls

Source of truth: `backend/app/core/permissions.py` (`Perm`, `RESOURCE_PERMS`,
`ROLE_PERMS`, `Scope`) and `backend/app/services/authz/`
(`AuthorizationService`, `PrincipalService`). Reader copy:
`docs/reference/permissions.md`.

`backend/app/services/access.py` holds `ResourceType` metadata and helpers
(`can_read_workflow_task`, `platform_skill_write_allowed`). Row and list
decisions go through `AuthorizationService`.

## Permission kinds

**Global** — binary, org-wide. A role that holds one holds it at `Scope.ALL`.

**Create** — one global permission per resource type (`agents:create`,
`collections:create`, …). Gate adding a row on create. A grant widens `edit` on
one row and does not grant create. Built-in roles hold create exactly where they
hold the matching edit (`tests/test_permissions.py`).

**Resource** — in `RESOURCE_PERMS`, carries a `Scope`:

```
agents:view  agents:configuration  agents:edit  agents:publish  agents:run
collections:view  collections:edit
skills:view  skills:edit
context:view  context:edit
tables:view  tables:edit
workflows:view  workflows:edit  workflows:run
secrets:view  secrets:edit
artifacts:view  artifacts:edit
datasets:view  datasets:edit  datasets:run
event_sources:view  event_sources:use  event_sources:edit
projects:view  projects:use  projects:edit
mcp:manage
```

## Scopes

| Scope | Reaches |
|---|---|
| `none` | Nothing |
| `own` | Rows this member created |
| `shared` | Own rows plus rows granted to them |
| `team` | Own rows plus team or org visibility |
| `all` | Every row in the organization |

The built-in matrix is `ROLE_PERMS`. Adding or re-shaping a role is an edit
there.

## Row — `AuthorizationService.authorize`

```
effective = max(role scope, grant on this resource)
```

A grant never applies across organizations. Pass the matching `Action` and
`Target` (`AgentTarget`, `SecretTarget`, …). `action_and_target` builds that
pair for a shareable row.

## List — `AuthorizationService.filter_query`

Build the product `Select`, then `filter_query` before count/pagination.
`shared_with_me` narrows in the product query, then still runs `filter_query`.

## UI batch — `AuthorizationService.accessible_ids`

Given rows already loaded, returns the ids the principal may exercise the
action on, using the same policy as `authorize`.

## No subject

A principal with `user_id is None` holds no grants. `PrincipalService.holds`
returns false for an anonymous principal. See
`docs/permissions.md#contexts-with-no-subject`.

## Agent grants

`agents:view` is discovery. `agents:configuration` is specs, exports, history,
and bindings. `use_only` is an agent-only grant below `read`. See
`docs/permissions.md#agent-profiles-and-configuration`.

## Custom roles

Custom roles live in `custom_roles` (`app/services/custom_role.py`). A
membership holding one has role `CUSTOM_ROLE` and a `custom_role_id`.
Permissions reach `Principal.role_perms`.

- Look up a stored membership with `role_has(member.role, perm, member.role_perms)`.
- Find who may do something with `member_repo.holding(perm, scope=...)` or
  `list_member_ids_holding`.
- Assigning a role is `Action.ROLES_ASSIGN`. Managing a custom role is
  `Action.ROLES_MANAGE`. Defining one is `Action.ROLES_DEFINE`.
- `NOT_IN_CUSTOM_ROLES` (`roles:manage`, `members:manage`, `org:delete`) cannot
  be part of a custom role.
- Resolve the actor through `PrincipalService`.
