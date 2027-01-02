# Remaining data paths after the leftover-rule moves

Date: 2026-12-30. Counts are `backend/app` only. This inventory does not change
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
| Unmatched conversation list (`user_id` without a matching reader) | engine sidebar reach without routine logs |
| Conversation search | `conversations:search` (shares and rooms, no trigger logs) |
| Unread console chats | `conversations:unread` (own chats only) |
| Waiting questions | `conversations:continue` (list reach plus edit shares, usable projects) |
| Room answering for a routine | `conversations:edit` with `turn=True`; archived and `source_conversation_id` stay product checks |
| Hand out a custom or built-in role | `roles:assign` |
| Shareable row / list / batch | `authorize` / `filter_query` / `accessible_ids` |
| Table list, including task-board allow and deny | `filter_query` / `tables:view` |
| Board reshape | `tables:manage` |
| Table view change or delete | `table_views:manage` |
| MCP organization list | `accessible_ids` / `mcp:manage` after the org product load |
| Shared MCP templates and portal grants | `mcp:manage_shared` |
| Memory own / shared / inspect / erase / shared write | `memory:*` Actions, reusing `context:*` and `members:manage` |
| Workspace listing | `filter_query` / `workspaces:list` |
| Read one workspace | `authorize` / `workspaces:view` (conversation open, project recovery, or listing reach) |
| Channels, budgets, invitations, telephony, evals, promotions override, artifact owner change, deployment admin flag | named leftover Actions |

Hand-built `Principal(...)` in `backend/app` lives only in `PrincipalService`.

## Keep as a second lock

- Repository `organization_id` filters (~1309 `organization_id ==` sites). These
  stamp or narrow a query. They are not a substitute for a missing engine check.
- `PrincipalService.holds` (~267 sites). A permission lookup stays a lookup.
  Turn it into a named engine action only when the call is a resource decision.
- Route `require(Perm)` gates. Those stay permission lookups at the door of a
  handler.
- `role_has` on a membership row (approval audience, briefing budgets). Those
  stay role lookups: `holds` would also apply the app-admin bypass.

## Door stays

`get_active_organization` still 404s a non-member before the request principal
is built. Peel it only after every data path below is classified and gated.

## Still decided outside the engine

These still answer an access question in a service, repository, or helper.
Moving any of them must keep today's allow and deny. If a move would change a
result, stop and ask.

**Domain helpers** that already compose engine checks or permission lookups:
agent configuration and run flags (`authorize` on `agents:*`, plus
`holds(org:settings)` for system agents), approvals remember/audit, skill
GitHub enable (owner/admin role name plus `skills:edit`), improvement
continue/variants, table comments (`tables:edit`), calendar board prefilter,
workflow cancel/resolve (`workflows:edit` / `workflows:run`), shipped-agent
model connect.

**Run-review transcript.** `may_review_transcript` uses
`visible_to_run_reviewer`, which is the list-preview membership rule, not
`conversations:view`.

**Sharing writes.** Standard resource share already asks `authorize` on the
type’s edit Action, then writes `resource_grants`. Chat share, chat revoke,
and room membership still decide in `ConversationShareService` and
`RoomService`. [M11](AGENTICOS_AUTHZ_CENTRALIZATION_PLAN.md#m11-unify-sharing-decisions)
moves those decisions onto named share Actions and keeps today’s allow and
deny.

## Not authz

Attribution, audit actor ids, and product filters (`owner_id == me` when the
caller asked for their own rows) stay at the call site.

## Not in this pass

No new Perms. `memory:*`, `evals:*`, `tables:manage`, and `workspaces:*` stay
Actions that reuse today's permissions. Conversation sidebar, search, and open
stay three reaches. Workspace listing and workspace open stay two reaches.
