# Deactivated members keep acting mid-run: rechecks skip the account check

- Labels: `bug`, `severity:medium`, `effort:m`, `security`
  (the drafts said `effort:s`; the merged change touches 7 files plus one repository
  signature, so `effort:m`)
- Type: Bug
- Project: VstormOS (board: AgenticOS, organization project 9), Status: Backlog
- Milestone: `W18 · Nov 30–Dec 4` (ends today); `W19 · Dec 7–11` if filed from Monday

Line numbers are at worktree HEAD `3da317803f`. They match `ec18eab3cf` (`main` when
the drafts were made): the backend has not changed since then.

## Problem

Deactivating an account (`User.is_active = False`) leaves the organization
membership row in place. The member repository says so itself
(`backend/app/repositories/member.py:72-76`): a role read with `member_repo.get` alone
"answers with the authority of an account that is refused everywhere a person signs
in". `member_repo.get_active`, `access.member_context` and `access.acting_member`
exist for runs that act for a person after the request that started them. Several
mid-run rechecks still read `member_repo.get`, or skip the membership read:

1. An admin deactivates member M (offboarding, or a compromised account) while M's
   long agent run is still going.
2. The next tool call opens a vault API key for M's external runtime, or hands M's
   ChatGPT/Codex sign-in tokens to a harness. It also keeps sending model requests on
   M's ChatGPT plan, binds M's subscription gateway scope, runs M's personal coding
   account, quotes project chats through conversation search, and edits pages M owns.
3. Each recheck passes, because the membership row is still there.

The run should stop at the next recheck, as it already does everywhere these
helpers are used (#1427 fixed the same class on the channel path).

This issue covers only the active-account check. A separate issue (group 1: F-107,
F-631, F-646) decides `is_app_admin` on deferred work. Do not change that flag here
(see "What must NOT change").

## The rule being enforced

A run that acts for a person does so only while that person is an **active member
now**: the membership row exists **and** the account can still sign in
(`User.is_active`). Every mid-run recheck reads the membership through
`member_repo.get_active` (or `access.member_context` / `acting_member`, where that
context is the one wanted). An ownership shortcut never comes before that check.

## Change list

"new, not in M0" means the row is not in F-103, F-616 or F-240. It came from
re-reading every `member_repo.get(` call in `backend/app/services`.

| `file:line` | Symbol | Today | Change to | Why |
|---|---|---|---|---|
| `backend/app/repositories/member.py:63-90` | `get_active` | No `for_update` parameter. The docstring (`:72-76`) says the difference matters only on nobody-signed-in paths and names two callers. | Add `for_update: bool = False`. When it is set, use `.with_for_update(of=OrganizationMember)` with `populate_existing`, as `get` does. Do not lock the `users` row. Update the docstring: mid-run rechecks are callers too. | Rows 5 and 10 hold a row lock today. Without this parameter they cannot switch without losing it. **new, not in M0** (enabler) |
| `backend/app/services/organization_secret.py:929` | `OrganizationSecretService.native_runtime_key` | `member_repo.get`, then `AuthContext(role=membership.role)`. A deactivated M passes. | `member_repo.get_active`. Keep the role-only `AuthContext`. Raise the same `NotFoundError("Secret not found")` when it returns `None`. | This is a credential export boundary: its docstring says the current member must have vault visibility. It is reached mid-run from `backend/app/agents/capabilities/external_acp/_keys.py:44`. (F-103, CS-010) |
| `backend/app/services/chatgpt_plan.py:318` | `VaultChatGPTCredentials.visible_to` | `member_repo.get` | `member_repo.get_active`. Return `False` when it returns `None`. | It decides whether a run may spend a person's ChatGPT plan. `ModelProfileService.resolve` calls it through `_may_spend` (`model_profile.py:1144`), and resolution also runs mid-run for the delegation model catalog (`agent_runner.py:6418`, `_catalog_entry` `:6508`). (F-103, CS-019) |
| `backend/app/services/chatgpt_plan.py:289` | `VaultChatGPTCredentials._row` (used by `load` and `assert_current`) | The owner-still-member check uses `member_repo.get`. | `member_repo.get_active`. Keep the same `BadRequestError` ("its owner left"). | It runs on every model request of a run. Without this change, a run that passed `visible_to` before the deactivation keeps sending requests on the deactivated owner's plan. **new, not in M0** |
| `backend/app/services/openai_codex.py:156` | `VaultCodexCredentials.visible_to` | `member_repo.get` | `member_repo.get_active`. Return `False` when it returns `None`. | It is asked before the coding agent writes sign-in tokens where Codex can read them (`coding_agent/_toolset.py:490`), and through `_may_spend` (`model_profile.py:1149`). (F-103, CS-023) |
| `backend/app/services/personal_coding.py:67` | `PersonalCodingSessionFactory._active_in` | `member_repo.get(..., for_update=lock)` | `member_repo.get_active(..., for_update=lock)` (needs row 1). | It is rechecked before each task (`:175`), during it (`:332`, `:349`, `:383`) and under lock before publication (`:370`). A deactivated owner keeps unsealing their personal coding account. (F-103, CS-024) |
| `backend/app/services/subscription_accounts.py:51` | `_member_scope` (used by `bind_to_person`) | `member_repo.get(..., for_update=True)`. The error message already says "An active membership is required". | `member_repo.get_active(..., for_update=True)` (needs row 1). | `ModelProfileService.resolve` (`model_profile.py:965-967`) binds the person's subscription gateway scope. That runs mid-run for the delegation model catalog. Lower impact: it spends the person's own subscription. **new, not in M0** |
| `backend/app/services/conversation.py:1012` | `ConversationService._member_ctx` | `member_repo.get`. Builds a role-only `AuthContext`. | `member_repo.get_active`. Keep the role-only context: do **not** call `access.member_context`, because that adds `is_app_admin` (see F-106 / group 1). Update the docstring to "`None` for a non-member or a deactivated account". | `conversation_search._readable` (`conversation_search.py:92`) calls `visible_project_ids` with no `reader`, so this builds the context. Both agent tools use it: `search_conversations` (`_toolset.py:160`) and `read_conversation` (`_toolset.py:226` → `search.read`, `conversation_search.py:133`). Every `get_conversation(..., ctx=None)` on a project chat uses it too, through `_project_allows` (`:1064`). (F-616, CS-031) |
| `backend/app/services/artifact.py:2035-2042` | `_may` (module-level function, not a method) | `if artifact.owner_user_id == user_id: return True` runs before `member_context`. A departed or deactivated owner's run views and edits the page. | Keep `owner_user_id is None and user_id is None → True`. For `user_id is None`, return `False`. Otherwise read `member_context` first and return `False` when it is `None`. Then return `True` for the owner, else `resolve_access`. | Its own docstring (`:2029-2033`) promises that a departed or deactivated member's run keeps no reach. Its callers are run publish (`:1000`), run open (`:1406`), the audience request (`:1924`, `:1930`) and follower notifications (`:1466`). (F-240, R-229) |
| `backend/app/services/artifact.py:1777-1779` | run page listing (`may_edit`) | `may_edit = item.owner_user_id == editor_user_id or item.id in editable`. The owner gets `True` with no membership read. | The owner shortcut applies only when `editor is not None`, or when both `editor_user_id` and `owner_user_id` are `None`. | This keeps the listing in step with `_may` after row 9. (F-240) |
| `backend/app/services/artifact.py:1721-1722`, `:1735`, `:1744-1753` | run page listing (reader) | Docstring: "A reader who is no longer an active member keeps only their own, as `_may` lets them open". `list_for_agent(member=False)` still lists the reader's own pages. | When `reader_user_id` is set but `member_context` returns `None`, list nothing. Fix the docstring. | After row 9, `_may` refuses to open those pages, so listing them points at pages the run cannot open. The draft did not mention this listing. **new, not in M0** (follows from F-240; see open question 2) |

That makes 11 rows: 7 from the M0 findings (F-103 ×4, F-616 ×1, F-240 ×2) and 4 new ones.

## What must NOT change, and why

- **Do not switch these sites to `access.member_context`** where they build a role-only
  context today (`organization_secret`, `chatgpt_plan`, `openai_codex`,
  `personal_coding`, `conversation._member_ctx`). `member_context` also carries
  `is_app_admin`. Whether deferred work keeps that flag is group 1's decision
  (F-107). Adding it here would quietly widen these checks for app admins. Swap
  `get` for `get_active` and nothing else. `artifact._may` already uses
  `member_context` and keeps it.
- **Chat socket**: `agent_session.py:674` `_chat_context`, `:2095` `_still_reads`,
  and `agent_chat.py:976` `_context`. Every frame that reaches them first passes
  `_reauthorize` (`agent_session.py:520-562`). That calls `authenticate_socket_token`,
  which refuses a deactivated account and closes the socket. By design, a turn that is
  already streaming finishes and the refusal takes effect at the next frame (#1437).
  The paid work inside that turn is what rows 2-8 protect.
- **Voice**: `voice/session.py:169` `still_allowed`. With a token, this path calls
  `authenticate_socket_token` first. A telephone call (no token) calls `live_contact`
  → `acting_member` (`telephony/runtime.py:460-462`) right before it. `:213`
  `socket_caller` runs at the handshake, after the socket was authenticated. F-103
  already dropped the voice heartbeat. Its stale `is_app_admin` is F-631, in group 1.
- **Socket subscribers**: `change_feed.py:640` and `live_browse.py:390`. Both call
  `authenticate_socket_token` on the same call.
- **`access.decider_context`** (`access.py:370`) uses `get` on purpose: it rebuilds
  the request's own context and checks `user.is_active` itself (`:368`).
- **`conversation_share.py:121` `_is_member`** is a tenancy check. Its docstring
  says plainly that it uses `get`, not `get_active`, on purpose.
- **`subscription_accounts.py:106` `queue_wipe`** is cleanup. It must still find the
  scopes of deactivated members.
- **Request and admin paths** stay as they are, because the request's own
  authentication already refuses inactive accounts. These are the remaining
  `member_repo.get(` sites: `sharing`, `group`, `invitation`, `member`,
  `organization`, `onboarding:62`, `directory/*`, `channels/discord_roles`,
  `channel_link`, `suggestions`, `file_upload:1127`, `agent.py:195`,
  `notification_delivery:406` (delivery reachability, not a run), and the
  `api/deps.py` request builders.

## Tests to add

`MagicMock` sessions cannot tell `get` from `get_active`. Use integration tests on
real rows (follow `backend/tests/integration/test_publisher_standing.py`), with three
cases per site: active member allowed, membership row present but account
deactivated refused, membership removed refused.

- `member_repo.get_active(for_update=True)` returns the row for an active member and
  `None` for a deactivated one. It locks only `organization_members`.
- `native_runtime_key` raises `NotFoundError` for a deactivated member.
- `VaultChatGPTCredentials.visible_to` returns `False`, and `_row` / `load` /
  `assert_current` raise `BadRequestError`, once the owner is deactivated.
- `VaultCodexCredentials.visible_to` returns `False` for a deactivated person.
- `PersonalCodingSessionFactory._active_in` returns `False` for a deactivated owner,
  with `lock=False` and with `lock=True`.
- `subscription_accounts.bind_to_person` raises `AuthorizationError` for a
  deactivated person.
- `ConversationService.visible_project_ids(user_id, org_id)` (no reader) returns `[]`
  for a deactivated member. `conversation_search.search` and `.read` do not return
  a project chat the member could read before the deactivation.
- `artifact._may`: a removed owner and a deactivated owner get `False` for
  `ARTIFACTS_VIEW` and `ARTIFACTS_EDIT`, and are not among the followers notified.
  An active owner gets `True`. `owner None` / `user None` still gets `True`. Update
  `tests/test_artifact_pages.py::TestMay::test_the_owner_may`: after the reorder it
  needs `member_context` patched. The run listing shows `may_edit: false` and no own
  pages for a deactivated reader or editor.
- Mark them `@pytest.mark.security`. The platform-layer files are under the 100%
  gate, so cover each new `None` branch.

## Structural follow-up

M2: replace these reads with one principal-service method for "the run's person,
now" (role-only, or with the app-admin flag, as group 1 decides). Add a source guard
test like `test_only_publisher_context_sets_the_fallback_flag` that refuses
`AuthContext(role=membership.role)` built from `member_repo.get` in run-time code.

## Supersedes

F-103 (primary; CS-010, CS-019, CS-023, CS-024), F-616 (CS-031) and F-240 (R-229).
Same class as #1427 (closed).

## Open questions

1. **Conversation search beyond projects.** After row 8, a deactivated member's
   run still searches their own chats, chats shared with them, and rooms they
   confirmably joined, because `readable_by` does not depend on a role. Should
   `conversation_search._readable` give an empty corpus when
   `acting_member(...)` is `None`? That would also cover a member who left, who
   today keeps chats shared with them.
2. **Own pages for a member who is gone.** The listing docstring
   (`artifact.py:1721-1722`) treats "keeps only their own" as intended. The `_may`
   docstring promises no reach at all. Row 11 follows `_may`. A maintainer should
   confirm which intent wins.
3. **Lock scope.** Is `with_for_update(of=OrganizationMember)` enough to serialize
   with deactivation, or should deactivation also take the membership lock? Today it
   updates only `users`, so a deactivation that lands during a locked
   `_active_in(lock=True)` publication is seen only at the next recheck.
4. **A turn already in flight on the socket** finishes its current model call
   (#1437 design). Is that acceptable for credential export, or should rows 2-6 be
   the only cut-off, as proposed here?
