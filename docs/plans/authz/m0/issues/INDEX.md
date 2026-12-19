# M0 authorization findings: issues by when to fix them

40 findings in `docs/plans/authz/m0/findings.yaml`. F-108, added after the first filing, was filed 2026-12-09 as #3973. 35 were filed 2026-12-08 as #3862-#3895 (F-501 is #2239); F-961, F-971, F-972 and F-981 were filed the same day as #3943, #3944, #3942 and #3941. Each draft
starts with a **When to fix** line; each folder's README says what the group means.
Bug fixes always land in their own PR (plan §6). A fix flips the matrix cases that
pin the finding as `suspicious` to the new answer in the same PR.

| Folder | Count | When |
|---|---|---|
| [`fix-now/`](fix-now/README.md) | 13 | Live bugs. File and fix now, independent of the milestones |
| [`m2/`](m2/README.md) | 15 | Fixed by M2 (construction sites, the 2026-12-04 decision) |
| [`m4/`](m4/README.md) | 6 | Fixed by M4 (named policies for shareable resources) |
| [`m5/`](m5/README.md) | 2 | Fixed by M5 (membership, parked calls) |
| [`latent/`](latent/README.md) | 4 | Not reachable today; fix whenever convenient |
| [`withdrawn/`](withdrawn/README.md) | 1 | F-104, false. Do not file |

File one issue per draft. F-501 is not filed: it duplicates #2239, which the
maintainer should reopen. The drafts are the text each issue was filed with; the issues are now the place
to discuss them. Each folder README lists the issue numbers.

---

## Earlier drafting notes (2026-12-04)

The text below predates verification, the folder split and findings F-331 and
F-9xx; the folders above supersede it.

> **Correction (2026-12-07), after the findings were verified:** F-104 is withdrawn (false). F-201 is latent, not reachable (`deps.py:631`). F-102 and F-206 are about a member app admin, not a non-member. F-239 is reachable through key narrowing, not custom roles. F-240 is security.

# M0 authorization inventory: draft issues (not filed)

Source: `docs/plans/authz/m0/findings.yaml` (25 findings, all `issue: pending`), line
numbers at `ec18eab3cf` (= `origin/main` at drafting; backend unchanged at worktree
HEAD `0097811669`). Drafted 2026-12-04. Nothing was created or edited on GitHub.

Board fields for every draft: Project VstormOS (#168 says the board is now named
"AgenticOS", organization project 9, formerly VstormOS), Status Backlog. Milestone:
`W18 · Nov 30–Dec 4` is the current week and ends today; if filed from Monday use
`W19 · Dec 7–11`. Open milestones: `Later · not yet scheduled`, `Self improving`,
`pydantic-ai-upstream`, W6–W17 (past, 0–1 open), `W18 · Nov 30–Dec 4`,
`W19 · Dec 7–11`, `W20 · Dec 14–18`. Labels used exist in the repo
(`bug`, `enhancement`, `documentation`, `severity:low|medium|high`, `effort:s|m`, `security`).

| F-ID | Proposed title | Severity | Labels | Duplicate / related issue | Drafter notes |
|---|---|---|---|---|---|
| F-201 | Memory: any API key can erase all memory about its own issuer, whatever its scopes | security | bug, severity:medium, effort:s, security | none; neighbours #2898, #1594 | Confirmed |
| F-202 | Memory: a key-started run rewrites org/project claims with the issuer's whole role | security | bug, severity:medium, effort:s, security | related #2899 (LM-3), #2421 | Core confirmed; end-to-end reachability of correct/share in a keyed run not traced; #2899 made these park for approval (mitigates) |
| F-203 | Sandbox: workspace listing shows private-chat workspaces that read-by-id refuses | consistency | bug, severity:low, effort:s, security | none; neighbour #137 | Confirmed; needs maintainer to pick the intended rule |
| F-101 | Seven sites build a subject-less AuthContext directly, one with role "owner" | consistency | enhancement, effort:s, security (Task) | none | Confirmed; no live defect |
| F-102 | A non-member app admin is accepted by requests, refused by the work they start | consistency | bug, severity:low, effort:m | context #3616 | Confirmed |
| F-103 | Mid-run credential rechecks let a deactivated member keep exporting keys | security | bug, severity:medium, effort:s, security | related #1427 (same class, closed) | Confirmed; group with F-616 |
| F-104 | Knowledge gaps: a key-started improvement session classifies with full role | security | bug, severity:medium, effort:s, security | follow-up to #2421 (closed; missed site) | Direct route already refuses keys; reachable only via improvement sessions started with a key - summary should say so |
| F-105 | subject_is_publisher_fallback docstring names two setters; there are four | consistency | documentation, effort:s (Task) | none | Confirmed; docstring only |
| F-106 | Web chat socket drops is_app_admin, refusing an app admin what other surfaces allow | consistency | bug, severity:low, effort:s | none | PENDING VERIFICATION; confirmed at cited lines; `_member_ctx` is also reached on run paths (F-616), so do not add the flag blindly there |
| F-107 | Background work started by an app admin runs with every permission | consistency (drafted as security) | bug, severity:medium, effort:m, security | none | PENDING VERIFICATION; confirmed; `member_context` is also used by interactive tool calls - decide its contract; fix also resolves F-631 and the effect behind F-209/F-210 |
| F-108 | Work queued by an app admin's deployment-admin token runs with the app admin bypass | consistency | bug, severity:low, effort:s, security | none | Filed #3973; key-started counterpart of F-107; pinned by M-WF-064 |
| F-501 | Coding agent hands its bound API key to any runner, including anonymous visitors | security | bug, severity:high, effort:m, security | **DUPLICATE of #2239** | #2239 closed 2026-10-19 with comment "not planned" but state reason COMPLETED; ask maintainer to reopen or re-close as not planned with the risk documented - do not file new |
| F-204 | Routines: app admin's standing action consent is accepted, then silently ignored | consistency | bug, severity:low, effort:s | related #3433 (open, W18, routine access redesign); #3293 | Confirmed; fold into #3433 |
| F-205 | Routines: source review accepts a personal:consent key, action consent refuses it | consistency | bug, severity:low, effort:s, security | related #3433 (open, W18) | Confirmed; a decision for #3433 rather than a standalone fix |
| F-206 | Channels: app admin can enable auto participation that then always fails | consistency | bug, severity:low, effort:s | none | Confirmed |
| F-207 | Notifications: security-event gate reads role names, so key scopes don't narrow it | consistency | bug, severity:low, effort:s, security | context #1598 | Confirmed, but impact limited: inbox is the issuer's own, who sees these in the console anyway |
| F-208 | Groups: route admits an app admin, GroupService refuses from the membership row | consistency | bug, severity:low, effort:s | context #2057 | Confirmed |
| F-209 | Keyed runs regain app-admin power in project tools without the admin scope | security | bug, severity:medium, effort:s, security | none | Confirmed; group with F-210 |
| F-210 | Keyed runs of an app admin can never call a catalog-discovered delegate | consistency | bug, severity:low, effort:s | none | Confirmed; group with F-209 |
| F-211 | Agents: Builders are offered edit/publish on the org assistant, then refused | consistency | bug, severity:low, effort:s | neighbour #2882 | Confirmed |
| F-239 | Published pages: listing reports the unconsented latest version for custom roles | consistency | bug, severity:low, effort:s, security | none | Confirmed; custom roles only |
| F-240 | Published pages: a departed or deactivated owner's run still edits their page | consistency | bug, severity:low, effort:s, security | class of #1427 | Confirmed |
| F-616 | Conversation search keeps quoting project chats to a deactivated member's run | security | bug, severity:medium, effort:s, security | class of #1427 | Confirmed; group with F-103 |
| F-631 | Telephony: a phone call keeps a revoked app admin's flag until hang-up | security | bug, severity:low, effort:s, security | none | Confirmed; subsumed by F-107 under the 2026-12-04 decision - file as an F-107 checklist item |
| F-646 | Document why eight deferred AuthContext rebuilds leave out is_app_admin | consistency | enhancement, effort:s (Task) | none | Confirmed; behaviour correct, comments only; complement of F-107 |
| F-851 | Inbox: pending approvals count is empty for members who can approve their own call | consistency | bug, severity:low, effort:s | neighbours #1203, #3392 | Confirmed |

## Suggested grouping (still one draft per finding)

1. **App admin flag on deferred work** - F-107 + F-631 (+ F-646 as a comments checklist). One decision, one change.
2. **Key-derived vs user-row `is_app_admin` in keyed runs** - F-209 + F-210 (same root; F-107's `member_context` change affects both).
3. **Accepted through the bypass on the request, refused by deferred work** - F-102 + F-204 + F-206 (validate deferred-work authority at configuration/queue time against the member role).
4. **Deactivated member passes mid-run rechecks (`member_repo.get` vs `get_active`)** - F-103 + F-616 (F-240 is the same class for page owners; keep separate or add as a checklist item).
5. **Routine reviews** - F-204 + F-205: fold into open #3433 rather than filing separately.
6. **API key scopes ignored in memory** - F-201 + F-202 (different code paths, same subsystem; separate issues are reasonable).
7. **Constructor documentation/hygiene** - F-101 + F-105 + F-646 could be one Task.

Standalone: F-104, F-106, F-203, F-207, F-208, F-211, F-239, F-851, F-501 (duplicate of #2239).

## Searches run (read-only)

`forget_person`, `erase memory api key`, `memory person erasure`, `key scopes memory`,
`share_memory organization claim`, `sandbox workspace connections:manage`,
`workspace listing conversation title`, `AuthContext.anonymous`, `subject-less context`,
`app admin not a member`, `is_app_admin job`, `deactivated member mid-run`,
`member_repo.get get_active`, `deactivated vault key`, `knowledge gap api key`,
`subject_is_publisher_fallback`, `web chat app admin`, `websocket is_app_admin`,
`app admin viewer chat`, `coding agent API key harness`, `routine action consent app admin`,
`standing consent approvals:decide`, `routine source review api key`,
`channel participation app admin`, `automatic channel participation`,
`security event notification role`, `notification gate owner admin key scopes`,
`group app admin`, `groups organization not found app admin`, `project tools app admin key`,
`deployment-admin scope key`, `delegation authority changed`, `assistant may_edit org:settings`,
`AI Architect Builder edit`, `page version consent tables:view`, `artifact consent served latest`,
`artifact owner departed`, `page owner deactivated`, `conversation search deactivated`,
`voice heartbeat app admin`, `telephone call heartbeat`, `inbox pending approvals count`,
`pending_approvals approvals:decide`, `authorization centralization`, `AuthContext construction`,
`authz`, `is_app_admin`, `app admin bypass`, `published page consent`, `Inbox approvals count`,
`routine consent ignored`, all with `--state all --limit 50`. Issue map #168 read: it has
no authorization cluster in the current snapshot; when filing, add one (e.g.
"Authorization centralization M0 findings") per `.claude/references/issue-triage.md`.
