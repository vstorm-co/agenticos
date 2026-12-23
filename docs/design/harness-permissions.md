# Harness Permissions compared with the AgenticOS approval path

This page compares the permission layer in Pydantic AI Harness 1.0 with how AgenticOS decides tool calls today:

- `Permissions(review=...)`;
- `max_mode` and `managed_rules`;
- `ask` and `deny` rules on tool arguments.

It is research for issue #4328. For each candidate it says adopt, wrap or no, and why, and it drafts the follow-up issues. It changes no product behaviour.

## Scope, versions and how it was read

Harness is read at the tag `v2.84.0` (commit `8876392c1b`, released 2026-12-22), which is the Harness 1.0.0 release: Harness ships with `pydantic-ai-slim` at a fixed minor offset.

- The changes the issue names first ship together in `v2.83.0` / Harness 0.83.0 (2026-12-19):
  - [pydantic/pydantic-ai#14835](https://github.com/pydantic/pydantic-ai/pull/14835) (`max_mode`, `managed_rules`) shipped in `v2.82.0` (2026-12-16);
  - [pydantic/pydantic-ai#16458](https://github.com/pydantic/pydantic-ai/pull/16458) (`Permissions(review=...)`) and #18436 (the non-string typing check on rule arguments) shipped in `v2.83.0`.
- This page reads `v2.84.0` rather than `v2.83.0` because it is the version #4327 moves to. Harness 1.0 also removes the 0.x shims, which matters for the private imports below.
- AgenticOS pins `pydantic-ai-slim>=2.81.0` and has `pydantic-ai-harness` 0.81.0 installed, which predates both PRs.
  - That pin is a transitional state: the move to 2.84 / Harness 1.0 is #4327 and runs in parallel.
  - Nothing below can be adopted before that move lands.

Harness references are links to `v2.84.0`. Base links:

- [`permissions/_capability.py`](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_capability.py)
- [`permissions/_rules.py`](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_rules.py)
- [`approval_reviewer/_capability.py`](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/approval_reviewer/_capability.py)
- [`_judge.py`](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/_judge.py)
- [`docs/harness/permissions.md`](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/docs/harness/permissions.md)
- [`THREAT_MODEL.md`](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/THREAT_MODEL.md)

AgenticOS is read from three heads, because two of the pieces compared are not on `main` yet:

| Tag | Head | Holds |
|---|---|---|
| (main) | `main` at `9d9ecfb538` | `RunReviewer`, `run_ambient_agent` |
| (#4296) | `fix/4288-approval-gate-in-run-approval` at `60db9d11ba` | the gate's in-run fix (#4288), the in-run approval reviewer (#4294, PR #4303), the voice scoping (#4301, PR #4317) |
| (#4322) | `feat/4298-pre-gate-judge` at `31735859a4` | the pre-gate tool-call judge (#4298) |

AgenticOS paths are under `backend/app/`. A line marked (#4296) or (#4322) may move before those PRs merge.

Nothing was prototyped. Every claim below is settled by reading. No model was called, and nothing was posted upstream.

## The two paths, in the order they decide

**Harness `Permissions`**: one capability, two hooks.

1. `after_tool_validate` holds a call only a person may approve as soon as its arguments are valid. This happens before core defers a `requires_approval=True` tool, so every deferral of such a call carries `person_only` ([L503-523](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_capability.py#L503-L523)).
2. `before_tool_execute` decides again on the current workspace ([L525-551](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_capability.py#L525-L551)). `_decide` checks, in order ([L676-704](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_capability.py#L676-L704)):
   - managed `deny`;
   - the person's `deny`;
   - managed `ask`;
   - protected paths;
   - `max_mode`'s blanket ask;
   - the person's `ask`;
   - the person's `mode`;
   - any `allow`;
   - the undecided rest.
3. `_settle` lets an approved or remembered call through ([L571-596](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_capability.py#L571-L596)). A `person_only` call runs only on an approval recorded as `'person'`. An `'agent'` approval leaves it held, and an approval recording no one is refused (L577-581).
4. In `'auto'`, `review` may clear what is still `ask` ([L553-569](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_capability.py#L553-L569), [L741-766](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_capability.py#L741-L766)).
5. What remains raises `ApprovalRequired` or is refused, for a deferred-call handler (such as `ApprovalReviewer`, or `approval_ask` for a person) to settle.

**AgenticOS**: four capabilities and the run's approval channel.

1. **Pre-gate judge** (#4322). `PreGateJudge.wrap_tool_execute` runs outside the gate (`agents/capabilities/approval/_judge.py:114`).
   - `yes` refuses the call and records a `rejected` row decided by the judge (L151).
   - `no`, `unsure`, a failure and a budget skip hand the call to the gate unchanged (L1-24, L195-201).
2. **Approval gate** (#4296). `ApprovalGate.wrap_tool_execute` (`agents/capabilities/approval/_capability.py:305`) gates a call:
   - by the spec's per-tool policy (`_spec_gates`, L256; `tool_needs_approval`, `_policy.py:29`);
   - by a tool that always asks, including per-call checks a capability declares (`always_asking_checks`, `_policy.py:101`);
   - by a session's `ApprovalMode.ASK_ALL` (L113-121);
   - by a routine's Ask first.

   It asks the approval channel and raises `ApprovalRequired` while the call is parked (L408-415). An approval runs exactly the approved arguments, revalidated when they differ from the call's own (L421-450).
3. **Approval channel** (`services/agent_runner.py:1537`, #4296). It parks, records and replays:
   - a standing consent writes an `approved` row at once (`standing_consent_by`, L1609; `full_chat_consent`, L1622);
   - `nobody_waits` refuses (L1597);
   - a resume's decision comes back through `decided` (L1567);
   - an in-run grant through `released`, keyed by the delegate level and call id (L1589).
4. **In-run approval reviewer** (#4296). `ChannelApprovalReviewer.handle_deferred_tool_calls` (`agents/capabilities/approval/_reviewer.py:94-117`):
   - asks a second model only about calls `reviewable` returns (`agent_runner.py:1795`), which are those `_reviewer_may_release` allows: parked by the spec's own policy and not always-asking (L1532-1534);
   - releases a call through `release_reviewed` (L1801);
   - never denies.
5. **A person** decides the rest:
   - in the approval queue (`may_approve`, `services/approval_policy.py:163`);
   - on a voice call through `VoiceApprovalBridge` (`take_parked` / `release_taken`, `agent_runner.py:1821-1838`);
   - or by a plan approval.
6. **Run reviewers** (main) read the run while it goes and steer it with a correction (`agents/run_reviewer.py:1-28`, class at L85). They do not decide tool calls.

## Side by side

| | Harness `Permissions` (+ `ApprovalReviewer`) | AgenticOS |
|---|---|---|
| **Decision points** | `after_tool_validate` (person-only hold), `before_tool_execute` (rules, mode, review), a deferred-call handler (reviewer, person) | judge (`wrap_tool_execute`, outside the gate), gate (`wrap_tool_execute`), channel (park, consent, resume), reviewer (deferred-call handler), person (queue, voice, plan) |
| **What a rule can match** | tool selector, argument globs, shell command words ([`_rules.py` L49-112](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_rules.py#L49-L112)); mode by tool kind (file write, command, `read_only=False`) | tool by stable id, per binding (`_policy.py:29`); per-call checks a capability declares in code (`_policy.py:101`); a session's ask-everything. No argument rule in the spec |
| **Who decides** | rule, mode, `review` function, `ApprovalReviewer` (`'agent'`), person (`'person'`) | judge (refuse only), spec policy, standing consent, reviewer (release only), person |
| **Person-only floor** | `person_only` on protected paths, managed rules, `max_mode`. Carried in metadata, checked against `approved_by` ([L1227-1265](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_capability.py#L1227-L1265)) | `gated_by_spec_alone` and `always_asks` on the parked entry. The channel refuses a reviewer release for anything else (`agent_runner.py:1532`). Approver authority comes from membership and grants (`approval_policy.py:163`) |
| **What is recorded** | span attributes on `execute_tool` ([docs L333-344](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/docs/harness/permissions.md#telemetry)); a denied call's `ToolReturnPart` with `outcome='denied'`; `answered_by` on a reviewer approval | a `tool_approvals` row per gated call, with `decided_by_user_id`, `decided_via` (`click` / `standing` / `plan` / `reviewer`) and `decided_by_reviewer` (`db/models/agent_run.py:657-683`, `:771-776`, `:822`; #4296) |
| **Budget** | the review claims a request on the run's usage before it is awaited, so `request_limit` bounds it; a claim that cannot fit is a failed review ([`approval_reviewer` L304-335](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/approval_reviewer/_capability.py#L304-L335)) | judge and reviewer go through `run_ambient_agent`: org and agent caps checked first, the call booked on the run's ledger, `AmbientCallSkipped` at a cap (`agents/capabilities/_ambient.py:43`, `:74`; main) |
| **Failure** | `ApprovalReviewer` maps a model failure or timeout to answer `None`, so the call stays with the person. A `review` function that raises fails the run: `_cleared` awaits it uncaught (L565) | judge and reviewer catch every failure and degrade: the judge hands the call to the gate, the reviewer leaves it for a person (`_reviewer.py:136-152`; `_judge.py:195-201`). The run never fails on them |
| **Deferral across workers** | `ApprovalRequired`, then `DeferredToolRequests` and a resume token. Remembered approvals live in message-history metadata in durable runs ([THREAT_MODEL L178](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/THREAT_MODEL.md)) | the run ends paused; the parked calls are rows; a resume in any worker reads the decision from the row into `decided` |
| **Delegates** | Harness `SubAgents` carries the managed layer to each delegate ([docs L318](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/docs/harness/permissions.md#limits-from-outside-the-run), `managed_layer_specs` L1398) | delegates come from `subagents-pydantic-ai` and are built with their own gate; grants are keyed by delegate level (`released`, `agent_runner.py:1589`) |

## Fit with the AgenticOS contracts

- **Organization authority from membership and grants.**
  - Harness rules are configuration of one `Permissions` instance. Its own threat model calls them "deterministic pattern filters, not security boundaries", which whoever controls the process can change ([THREAT_MODEL L176](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/THREAT_MODEL.md)).
  - `approved_by` is a claim by the code that answered, not proof ([docs L113](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/docs/harness/permissions.md#who-approved), THREAT_MODEL L170).
  - AgenticOS decides who may approve from membership and grants (`may_approve`) and records the decider on the row. A Harness rule can sit inside that model, but it cannot replace it.
- **Budgets checked before every model call and recorded on failure.**
  - Harness bounds a review by the run's `request_limit`, not by money, and books it on the run's usage only.
  - Our second models go through `run_ambient_agent`, which checks the organization and agent caps. A Harness `review` or `ApprovalReviewer` used as is would bypass that check.
- **A judge that only blocks; unsure, error and budget skip go to the gate.**
  - #4322 does this before the gate. Harness has no judge in `Permissions`.
  - Harness `review` is the opposite shape: it *clears* calls that would otherwise ask or run.
- **Secrets never in the reviewer's prompt.**
  - Harness sends the arguments as JSON, and optionally the conversation, to the reviewer's provider ([`_judge.py` L67-90](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/_judge.py#L67-L90); THREAT_MODEL L174).
  - Our reviewer and judge use the same `tool_call_prompt` with the parked arguments as they are (`agent_runner.py:1795-1799`; `_reviewer.py:124-130`).
  - Neither side scrubs secret-shaped values from the prompt. See follow-up D.
- **Private tool visibility.**
  - Harness has no notion of a call only some people may see.
  - Ours: `private_approval_fields` hides a parked call's private keys from people who may not see its run (`_policy.py:114`), and the judge refuses a private call without writing its row (`_judge.py:67`).
  - Any rule layer we add has to keep that: its refusal must not repeat the arguments.

## Candidates

### `Permissions(review=...)`: no

`review` decides only calls the `'auto'` mode would ask about or let run: shell commands no `ask_commands` pattern matches, and tools annotated `read_only=False` ([L369-379](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_capability.py#L369-L379), [L741-766](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_capability.py#L741-L766)). AgenticOS has no permission mode. A call is gated by the spec's per-tool policy, and the in-run reviewer (#4294) already decides exactly the calls that policy alone parked, through the channel, with a row.

Three more reasons not to take it:

- It approves by returning `True` from inside `before_tool_execute`, with no row.
- A `review` that raises fails the run (L565).
- The model call it makes is not checked against our caps.

The hypothesis held.

### `max_mode`: no

`max_mode` caps the *mode*: what it holds is file writes, commands and IPython cells, plus `read_only=False` tools in `'auto'` (docs "Limits from outside the run"). Our tools are capability tools keyed by id, not file and shell kinds. The one session-wide tightening we have is `ASK_ALL`, which already only tightens and is a person's choice (`_capability.py:113-121`). An organization ceiling expressed as a mode would gate nothing our agents call.

**Changed from the plan.** The plan had `max_mode` and `managed_rules` together as "wrap". Reading `_held_by_mode` and `_undecided` showed the mode holds tool kinds we do not have, so `max_mode` alone is a no. The useful half is `managed_rules`.

### `managed_rules`: wrap, as an organization tool policy in the gate

The idea fits a gap we have. Today an organization cannot say "every agent asks before `send_email` to outside our domain" or "no agent calls `delete_*`" in a way a spec author cannot loosen. The guarantees we would copy:

- every `deny` before any `ask`;
- a managed `ask` that only a person may approve;
- a managed `deny` that refuses even an approved call ([L351-358](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_capability.py#L351-L358), [L676-684](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_capability.py#L676-L684)).

We cannot add the Harness capability as it is:

- Its `ApprovalRequired` would park a call outside our channel. Since #4288 the channel stops a run whose call was approved outside the queue (`agent_runner.py:1721`, `:1922`; #4296).
- Its rules are per-instance configuration, while ours would be organization data resolved per run.
- The matcher that evaluates a rule (`_decided`, the `_rules.py` helpers) is private.

So wrap: store the rules per organization, resolve them when the run's agent is built, and evaluate them in `ApprovalGate` before the spec's policy:

- `deny` returns a refusal;
- `ask` parks the call as always-asking, so the reviewer, standing consent and full-chat consent cannot release it.

Use Harness's semantics, deny over ask over allow, with argument globs matched case-insensitively for ask and deny ([docs "Rules"](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/docs/harness/permissions.md#rules)), and keep `PermissionRuleSpec`'s shape ([`_rules.py` L114-122](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_rules.py#L114-L122)) so a rule reads the same in both. Follow-up A.

### `ask` and `deny` rules on tool arguments: wrap, as a spec field after A

Argument rules are the part of `rules` that maps to us. Today an argument condition can only come from a capability's code (`always_asks_when`, `_policy.py:101`), so a spec author cannot say "ask when `to` is not `*@acme.com`". Harness's 2.83 typing check makes such a rule safe to write: a rule that globs an argument a tool takes as a non-string raises `UserError` when the tools are prepared ([L482-501](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_capability.py#L482-L501), [L965-982](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_capability.py#L965-L982)). We would do that check at publish instead, where a spec is refused with a field.

It is the same evaluator as A, with the spec as the source and without the person-only floor. A spec `ask` parks like the spec's own policy, so the reviewer may release it. Build it after A, on A's matcher. Shell `command` rules are out: our agents' shell runs inside the sandbox, whose own controls are the boundary. Follow-up B.

### `approved_by` / `person_only` metadata: no change now

**Changed from the plan**, which said adopt. Our floor is enforced in the channel, which refuses a reviewer release for anything not parked by the spec alone (`agent_runner.py:1532`). That holds whatever any handler's metadata says. Harness says itself that the metadata is a claim, not proof (THREAT_MODEL L170).

Our gate raises a bare `ApprovalRequired()` (`_capability.py:415`), so a third-party handler sees no `person_only`. Adding it would only matter for a Harness `ApprovalReviewer` in the run, which #4288 already refuses. Keep reading `person_only_request` in our reviewer (`_reviewer.py:106`) and revisit if A lands.

### Remembered approvals: no

`remember=True` keeps an approval in process memory, or in durable runs in message-history metadata that "nothing verifies that the run recorded" (THREAT_MODEL L178). Our standing consent is a person's choice on a conversation, recorded as a `standing` row with the account that gave it (`agent_run.py:657-683`), and revocable with an audit entry (`approval.consent_revoked`, `services/approvals.py:782`; main). A history marker would be a second, unaudited consent.

## What the approval path uses from Harness privately, and Harness 1.0

This section covers the approval path only. The repository has other private Harness imports (guardrails, durable code, loop guard, run reviewer, sandbox). Their names still exist at `v2.84.0`; their signatures were not checked.

The approval path's private imports:

- from the private module `pydantic_ai_harness._judge`: `TRANSCRIPT_FORMAT_NOTE` and `tool_call_prompt` (`_reviewer.py:47`, #4296), and the same two plus `JudgeAnswer` (`_judge.py:37`, #4322);
- `_REVIEWER_INSTRUCTIONS` (`_reviewer.py:48`, #4296);
- `person_only_request`, from `permissions._capability` rather than the package root (`_reviewer.py:49`);
- `_JUDGE_INSTRUCTIONS` (`_judge.py:38`, #4322).

**The hard break: an `ImportError`.** At `v2.84.0`, `_judge.py` no longer defines `TRANSCRIPT_FORMAT_NOTE`, and nothing else in the tree does. Harness's own reviewer and judge use `HARNESS_HISTORY_NOTE` from `compaction/_shared.py` ([L614](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/compaction/_shared.py#L614)). `JudgeAnswer` and `tool_call_prompt` are still there (`_judge.py` L31, L67).

`agents/factory.py` imports the reviewer module (`:53`, #4296) and the judge module (`:54`, #4322). So after the #4327 bump, the application fails to load `app.agents.factory` before any call is reviewed.

**Behind it, a `KeyError`.** In Harness 1.0, `_REVIEWER_INSTRUCTIONS` gains a `{consequence}` placeholder ([L47-53](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/approval_reviewer/_capability.py#L47-L53); 0.81.0 has only `{question}` and `{transcript_format}`). Our reviewer formats it with those two names (`_reviewer.py:131`), outside its `try`. After the #4327 bump, every reviewed call would raise `KeyError` and fail the run.

`_JUDGE_INSTRUCTIONS` still takes the same two names.

Both breaks are reported to #4327 rather than filed separately: the fix belongs in the bump. It can take `HARNESS_HISTORY_NOTE` and pass `consequence`, or keep our own copy of the text.

## What we would ask upstream (not filed)

- **Export the rule matcher.** A public `PermissionRule.matches(tool_def, args)` or a `decide(rules, ...)` function would let a platform enforce rules in its own gate instead of re-implementing glob, path and case semantics.
- **Make the reviewer and judge prompts public.** Export them, with the transcript note they append and their placeholders documented. A private prompt we format ourselves breaks on a release, as the removed `TRANSCRIPT_FORMAT_NOTE` and the new `{consequence}` show.
- **Re-export `person_only_request` from `pydantic_ai_harness.permissions`.** It is documented for approval handlers ([L1227-1238](https://github.com/pydantic/pydantic-ai/blob/v2.84.0/src/pydantic_ai_harness/pydantic_ai_harness/permissions/_capability.py#L1227-L1238)) but lives in a private module.
- **Catch a failing `review` in `Permissions`, or document that it does not.** `_cleared` awaits it uncaught (L565), while `ApprovalReviewer` maps its own failures to "ask the person".
- **Reconcile two upstream statements about delegates.** The docs say `SubAgents` holds delegates to the managed layer whether or not it shares the `Permissions` (docs L318). The threat model says a sub-agent is held to them only when the parent's `Permissions` reaches it through `shared_capabilities` (THREAT_MODEL L176).

## Follow-up issue drafts

For the coordinator to file. Effort is a first estimate.

**A. Organization tool rules that an agent's spec cannot loosen.** `enhancement`, `security`, `effort:l`.

- **Problem:** an organization has no tool policy above the spec. Every gate is the agent author's to set or clear.
- **Scope:**
  - organization-scoped rules (`deny` / `ask` / `allow` on tool id and argument globs, `PermissionRuleSpec` shape) with a migration and an admin page gated on a new permission;
  - resolved when a run's agent is built and evaluated in `ApprovalGate` before the spec's policy;
  - deny before ask; a managed `ask` parks as always-asking, out of reach of the reviewer and of standing and full-chat consent;
  - a refusal that does not repeat the arguments;
  - delegates held to the same rules.
- **Acceptance:**
  - a spec `required: default` cannot lift a managed ask;
  - an approved call is still refused by a managed deny;
  - the reviewer never releases a managed ask;
  - tenant isolation tests;
  - the rules are in the audit log.
- **Depends on:** #4327.

**B. Argument rules in the agent spec.** `enhancement`, `effort:m`.

- **Problem:** a spec can gate a tool, but not a tool *with these arguments*.
- **Scope:**
  - `tool_rules` on the spec (`ask` / `deny`, tool id, argument globs), evaluated by A's matcher after the managed rules;
  - publish refuses a glob on a non-string argument, naming the field;
  - a spec `ask` parks like the spec's own policy (reviewable);
  - no shell `command` rules.
- **Acceptance:**
  - stored specs without the field load unchanged;
  - YAML export and import round-trip;
  - a misspelled argument name is refused at publish.
- **Depends on:** A.

**C. Harness 1.0 private imports in the approval path.** The removed `TRANSCRIPT_FORMAT_NOTE` and the new `{consequence}`. Folded into #4327 rather than filed (see above).

**D. Scrub secret-shaped values from the reviewer's and the judge's prompt.** `security`, `effort:s`.

- **Problem:** the parked arguments, and with `include_conversation` the conversation, go to the second model's provider as they are. The issue's contract is that secrets never reach a reviewer's prompt.
- **Scope:** pass the prompt through `app.core.redaction` before `run_ambient_agent` in `_reviewer.py` and `_judge.py`. The call still runs with its real arguments.
- **Acceptance:** a parked call whose arguments hold a key-shaped value reaches the reviewer and the judge with it redacted, and runs unchanged on approval.

## Limitations

- Read, not run. No prototype and no model calls, so nothing here measures how often a Harness rule or a reviewer would fire on our tools.
- Two of the compared pieces are on unmerged branches (#4296, #4322). Their line numbers may move.
- Follow-up D assumes a value in a tool's arguments can be secret-shaped. Whether our capabilities ever put one there was not surveyed.
