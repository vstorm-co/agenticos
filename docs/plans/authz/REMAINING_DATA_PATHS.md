# Remaining data paths after the leftover-rule moves

Date: 2026-12-29. Counts are `backend/app` only. This inventory does not change
allow or deny.

Full coverage means every tenant read or write is `authorize`, `filter_query`,
`accessible_ids`, Postgres RLS, or an allowlisted stamp/filter. That bar is not
met. The organization door therefore stays.

## Already on the engine

| Rule | Where it decides now |
|---|---|
| Org admission (`org:act`) | `AuthorizationService.decide`; `PrincipalService` maps refuse to today's 404 / `None` / `PrincipalRevokedError` |
| Custom-role manage | `roles:manage` |
| Custom-role definition ceiling | `roles:define` (`NOT_IN_CUSTOM_ROLES`, strictly below the requester) |
| Open one conversation | `conversations:view` |
| Change one conversation | `conversations:edit` |
| Notification conversation batch | `accessible_ids` / `conversations:view` |
| Sidebar conversation list, when the reader is the request principal | `filter_query` / `conversations:view` (today's sidebar reach, not the open rule) |
| Conversation search | engine search reach (today's search rule: shares and rooms, no trigger logs) |
| Hand out a custom or built-in role | `roles:assign` |
| Shareable row / list / batch | `authorize` / `filter_query` / `accessible_ids` |

Hand-built `Principal(...)` in `backend/app` lives only in `PrincipalService`.

## Keep as a second lock

- Repository `organization_id` filters (~1309 `organization_id ==` sites). These
  stamp or narrow a query. They are not a substitute for a missing engine check.
- `PrincipalService.holds` (~267 sites). A permission lookup stays a lookup.
  Turn it into a named engine action only when the call is a resource decision.

## Door stays

`get_active_organization` still 404s a non-member before the request principal
is built. Peel it only after every data path below is classified and gated.

## Still decided outside the engine

These still answer an access question in a service, repository, or helper.
Moving any of them must keep today's allow and deny. If a move would change a
result, stop and ask.

**Conversations, lists without a matching reader.** A listing that names a
`user_id` and no matching request principal still builds today's repository
reach. Unifying sidebar, search, and open would change who sees shares, rooms,
and trigger logs; that change waits.

**Conversation list SQL still used as a second lock.** Unread counts, waiting
questions, and listings with no matching reader still call `_reachable_by`.

**Domain helpers** (named `may_` / `_may_` outside `services/authz`): agent
configuration and run flags, rooms answering, workspaces, memory write, tasks,
approvals remember/audit, artifact consent and ownership, MCP manage, skill
GitHub enable, improvement continue/variants, table comments/views/calendar,
workflow cancel/resolve, promotion override, shipped-agent model connect.

**Other domains** from the earlier full-coverage gap: memory, channels,
telephony, MCP, evals, invitations, budgets. Each still needs a row policy
before its lists move.

## Not authz

Attribution, audit actor ids, and product filters (`owner_id == me` when the
caller asked for their own rows) stay at the call site.
