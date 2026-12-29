# The catalog, the matrix, and how access resolves

Source of truth: `backend/app/core/permissions.py` (catalog + role matrix) and
`backend/app/services/authz/` (`AuthorizationService.authorize`,
`filter_query`, `accessible_ids`, and named policies). Regenerate the reader-facing
version with the docs build — `docs/reference/permissions.md` is mkdocstrings over
these docstrings.

`backend/app/services/access.py` holds `ResourceType` metadata (grant lookup keys),
minimum grant levels per permission, and unrelated helpers (`can_read_workflow_task`,
`platform_skill_write_allowed`) — **not** row or list resolution.

## Two kinds of permission

**Global** — binary and org-wide. You may manage members, or you may not.

```
approvals:decide  audit:read       budgets:manage    channels:manage
connections:manage  models:manage  mcp:manage        members:manage
org:delete        org:settings     roles:manage      runs:view
api_keys:create   api_keys:view    api_keys:revoke
```

**Create** — one global permission per resource type (`agents:create`,
`collections:create`, `skills:create`, `context:create`, `tables:create`,
`workflows:create`, `secrets:create`, `artifacts:create`, `datasets:create`,
`event_sources:create`, `projects:create`). Gate a route or service path that
*adds* a row on it, never on `<resource>:edit`: a grant widens `edit` on one row
and must not become the authority to make new ones. Every built-in role holds
`create` exactly where it holds the matching `edit` at some scope;
`tests/test_permissions.py` holds that invariant. Adding an MCP connection requires
`mcp:manage`. Saving a chat visual requires `artifacts:create`. An agent
publishing a new app for a member checks `can_create_run_artifact` before
inserting the page. Custom roles need `artifacts:create`. Built-in roles retain
the ability to publish through an authorized run.

**Resource** — carries a `Scope`, answering *which* rows.

```
agents:view  agents:configuration  agents:edit  agents:publish  agents:run
collections:view  collections:edit
skills:view  skills:edit
secrets:view  secrets:edit
```

`RESOURCE_PERMS` is the set that distinguishes them. A global permission is
`Scope.ALL` for any role that has it at all (`_ALL_GLOBAL`).

## Scopes

| Scope | Reaches |
|---|---|
| `none` | Nothing |
| `own` | Rows this member created |
| `shared` | Own rows plus rows explicitly granted to them |
| `all` | Every row in the organization |

## The role matrix

| | Owner | Admin | Builder | Operator | Member | Viewer |
|---|---|---|---|---|---|---|
| `agents:view` | all | all | all | all | shared | shared |
| `agents:configuration` | all | all | all | own | own | own |
| `agents:edit` | all | all | shared | — | own | — |
| `agents:publish` | all | all | shared | — | — | — |
| `agents:run` | all | all | all | all | shared | — |
| `collections:view` | all | all | all | all | shared | shared |
| `collections:edit` | all | all | shared | — | own | — |
| `skills:view` | all | all | all | all | shared | shared |
| `skills:edit` | all | all | shared | — | own | — |
| `secrets:view` | all | all | shared | shared | shared | — |
| `secrets:edit` | all | all | own | — | own | — |
| `approvals:decide` | ✓ | ✓ | — | ✓ | — | — |
| `runs:view` | ✓ | ✓ | ✓ | ✓ | — | — |
| `mcp:manage` | ✓ | ✓ | ✓ | — | — | — |
| `connections:manage` | ✓ | ✓ | ✓ | — | — | — |
| `models:manage` | ✓ | ✓ | — | — | — | — |
| other global | ✓ | ✓ except `org:delete` | — | — | — | — |

The reasoning behind each row is in the matrix's own comments. Two worth knowing:

- **Builder** sees the whole org to learn from it but edits only what is theirs or
  was shared, so one builder cannot rewrite another's agent.
- **Operator** keeps the running system healthy — approves, watches, reruns — but
  does not build.

## Row access — `AuthorizationService.authorize`

```
effective = max(role scope, grant on this resource)
```

Better of the two, never worse. Sharing one agent with a Viewer works without
promoting them, and a Builder's org-wide view is not taken away by the absence of a
grant.

Policies check tenancy and role scope first; grants widen access when scope alone does
not reach the row. **A grant never applies across organizations.**

## List access — `AuthorizationService.filter_query`

Build the product query (search, sort, filters), then AND the engine predicate before
count/pagination. Role `Scope.ALL` yields `SeeAll` (no reach AND). No subject → empty
result, never full org.

`shared_with_me` narrows with grant ids in the product layer, then still runs
`filter_query`.

## UI batch — `AuthorizationService.accessible_ids`

Given candidates already loaded, returns ids the principal may exercise the action on,
using the same policy as `authorize` without N per-row calls.

## Contexts with no subject

An API key, an embed session and a channel run have no `user_id`. They cannot hold
grants, so every scope narrower than `all` resolves to nothing for them, and listings
return empty unless the role scope is `all` for that action. See `docs/permissions.md`
for what each surface is allowed to do instead.


Agent discovery is not configuration access. `use_only` is an agent-only grant
for discovery and chat, below `read`. Existing `read`/`use`/`edit` keep their
meaning; agent run checks exclude `read` while combining a person's direct and
group grants, so `read` plus `use_only` preserves both actions. Use the public
card route for discovery and `agents:configuration` for specs, exports, history
and binding inspection. See `docs/permissions.md#agent-profiles-and-configuration`.

## Custom roles

An organization's own roles live in `custom_roles` (`app/services/custom_role.py`).
A membership holding one carries the role string `custom` (`CUSTOM_ROLE`) and a
`custom_role_id`; the role's permissions arrive with the membership through a joined
relationship and reach `Principal.role_perms`. Rules worth knowing before touching
anything that reads a role:

- **Read a membership's authority with its grants.** `role_has(member.role, perm,
  member.role_perms)` and `Principal(..., active_member_role=member.role,
  role_perms=member.role_perms)`. A `custom` role without its grants holds nothing -
  fail closed, never somebody else's authority.
- **Never list role names to find who may do something.** Use
  `member_repo.holding(perm, scope=...)` / `list_member_ids_holding`, which match
  built-in roles by the catalog and custom roles by their stored permissions.
- **Assigning and defining use `outranks`.** `may_assign` adds `roles:manage` for a
  custom role; `NOT_IN_CUSTOM_ROLES` (`roles:manage`, `members:manage`,
  `org:delete`) can never be part of one. Defining, changing and giving a custom
  role is in person only (no key, no MCP client, no impersonation).
- **Deleting is `RESTRICT`.** Every reference - membership, invitation, directory
  and Discord mapping, deployment default - is `ON DELETE RESTRICT`.
