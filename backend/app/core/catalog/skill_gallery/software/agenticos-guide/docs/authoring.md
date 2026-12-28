---
title: "Authoring assistant"
description: "The authoring assistant reads what people rated down and how runs ended, and suggests changes to an agent's instructions, tools, configuration, skills and context files. A person decides each one."
---

# Authoring assistant

The **authoring assistant** improves agents from evidence. It reads what people
rated down and how runs ended, and suggests changes to an agent's instructions,
to the names and descriptions of its tools, to its
[configuration](#configuration), and to the skills and context files it uses. It
never changes anything on its own: each suggestion waits for a person, an accepted
one lands in the [draft](concepts.md), and nothing reaches anybody until the
draft is published.

It does three things:

- **Improve** an agent: suggest changes from its rated-down and failed runs. In the
  console every **Improve** opens the [Improve wizard](#the-improve-wizard); a
  one-off request is still available through the API.
- **Verify** your own edits: compare the draft with the version it is based on -
  the latest published one - against the same evidence, and say what the edits improve, what they risk and what they
  removed.
- **Improve a context file**: suggest a new body from the runs that read it. A
  skill is improved step by step on its own page - see
  [Improving a skill](skills.md#improving-a-skill).

In Agent Builder, **Build** contains the configuration and **Test** opens the interactive draft panel. Open **Evals** to compare a draft with a published version on a dataset or start **Improve**. The estimate appears before execution. The legacy evidence-based verify endpoint remains available for API compatibility.

**Improve** opens the improvement session. The selected dataset's **Settings** owns the improvement model and any dataset-specific guidance, added below the platform's rules for the helper and never in place of them; helpers have code defaults and no editable agent-catalog page. The context file improvement dialog chooses a model directly. Runs retain the existing budget checks and Activity records.

## What it reads { #what-it-reads }

An assistant can draw on several [rooms](https://vstorm-co.github.io/agenticos/console/#rooms) in one request. To read a stored report or decide on a suggestion, you need to belong to every room it used, including rooms the suggestion does not quote. This also applies to skills and context files. Leaving a room removes access to these results.

If a search uses training examples from a room, the same rule covers the variants it generates, their explanations and any edits you select. People outside the room can still see scores and progress.

When you test a suggested change, its instructions stay private even if the questions are public. To open the evaluation, you need to belong to every room used to prepare the change. To see the answer and how it was judged, you also need access to the rooms the question came from.

What the assistant reads is gathered for it, from the last 30
days of the agent's runs:

- answers people rated down, with their comments first;
- runs that failed, hit a budget or were blocked by a guardrail;
- answers rated up, as the contrast.

A [later outcome](#outcomes) counts as a rating: a `bad` one with the answers
rated down, its label and note read as their comment, a `good` one as the
contrast. An unrated run that succeeded says nothing either way and is not read. Neither is
a test from the Builder's test panel, a delegate's run or
[platform work](https://vstorm-co.github.io/agenticos/governance/#what-the-dashboards-aggregates-show).

The built-in assistant has no tools. A helper agent picked in its place may bind
`thinking`, `knowledge`, `context` or `skills` and nothing that reaches further, and one that
searches is given the knowledge bases of the agent it improves. Improving an
agent, its instructions are the dataset's improvement instructions, or the
built-in ones - never those of its own published version. A skill's Improve
session runs it as published, with its own instructions.

**It learns from training cases only.** Alongside rated chat runs, the assistant reads failed training answers, confirmed regressions, judge reasoning and Review notes from accessible [datasets](datasets.md). It receives training pass rates by tag and judge criterion, plus fixed and broken counts. Holdout questions, answers and grades never enter its prompt. Judge runs and the assistant's own runs remain excluded.

When there is more to read than fits one request, the runs are read in groups
first and the suggestions are written from what each group showed.

If an evidence source account is erased while the model is working, the entire generated result is discarded, including summaries, proposed bodies and the helper's recorded model input/output. The request fails with an explanation so it can be started again using current evidence. Already incurred costs remain recorded.

### Outcomes reported later { #outcomes }

Whether an answer worked is often known only after the run: the customer
replied, the deal closed, the email bounced. Report it with
`POST /runs/{run_id}/outcomes` - a `label` such as `deal_won`, a `verdict` of
`good`, `bad` or `neutral`, and optionally a `value`, a `note` and when it
happened - or let an agent report it with the platform tool
`report_run_outcome`. Both need `runs:view` and `agents:run`, so a read-only key
cannot write evidence, and a run still going is refused. Reporting the same label
again replaces it, so a retrying system does not count twice; a run holds at most
20 labels.

A `bad` outcome is then read here, and a case kept from that answer with **Add
to dataset** takes it as its note when nobody commented on the answer; evals of
that dataset measure against it. The run's detail in Activity lists its
outcomes. A note is the reporter's words: their data export lists it, and
erasing them clears it wherever it was copied.

### Every quote is checked { #every-quote-is-checked }

Each suggestion carries a rationale and the evidence behind it: the runs it rests
on and quotes from them. Before anybody sees a suggestion, each quote is checked,
word for word, against the run it names. A quote that is not there, a run that is
not among those the assistant read, and anything past twelve items or six hundred
characters is dropped, and the suggestion says how many were. Reading assistant
requests, findings and proposed text requires `runs:view`: generated summaries
and changes can contain conversation content even when explicit quotes are absent.

The check proves that a quote is in its run, not that it bears on what it backs:
a real quote about something else passes it. So a Verify finding names the line
of the edit it is about, and the line must be part of the edit. The strip shows
that line above the finding's quotes, for the reader to judge whether they back
it. A finding that the edit is supported, left with no quote that could be
checked, is not shown.

When an assistant request - a Verify, or an Improve through the API - finishes while the Evals tab is open, a result dialog shows the reviewed answer count, proposed and recorded changes, and rejected proposals with their reasons. You can reopen it with **Review result**. An empty result says that nothing could be applied and shows no expected effect. Expected-effect prose containing raw run identifiers is replaced with a description counting the linked source answers.

Every changed text - instructions, a tool description, a context file - shows as a diff: removed and added lines with the changed words marked, a few unchanged lines around each change and the rest folded, unified or side by side on a wide screen. Each change keeps its rationale and linked evidence; each piece of evidence is named by what it is - a test question from the dataset (**Test question 2**) or a real chat (**Conversation 1**) - with the question that was asked, and the improver is told to cite it by exactly that label. Run identifiers in a rationale show under the same label.

After a check completes, readers with `runs:view` can compare answers from both arms in the dialog and open the full check. Before a check, it asks you to run one. An agent with no suggestions shows no Suggestions card.

## Suggestions { #suggestions }

Suggestions from an improvement session, a Verify or the API wait on the
**Suggestions** section on the agent's **Evals** tab. Each
suggestion shows the passage it changes in its surroundings, why, and the
evidence, and each is decided on its own:

| Action | What happens |
|---|---|
| **Accept** | The change is written into the draft. Nothing is published. |
| **Edit** | Your own wording is accepted in place of the suggestion. For instructions, the whole text opens: the current version beside the proposed one you edit, with the diff redrawn as you type. Only the suggested passage is saved; text outside it is changed in the instructions editor. |
| **Dismiss** | Recorded; no later request, Verify or Improve session suggests it again until the agent is next published. |
| **Undo** | Reverses the decision while it still fits the draft. |

A suggestion whose text holds characters a person cannot see - a control
character other than a newline or a tab, a bidirectional control, a Unicode tag
character - is not recorded, and one stored before is refused by a check and at
**Accept**; so is such a proposal for a skill or a context file, a search
variant, a skill created from an idea and a person's own wording. Zero-width characters are let through, and every diff
writes each one out by its code and says so. A Windows line break or a lone
carriage return is read as a newline and stored as one.

A suggestion reworded at an Improve session's **Changes** step shows that
wording, marked **Reworded at the Changes step**: it is what Accept writes, and
**Edit** starts from it.

A suggestion anchors on where its passage sat and what surrounded it, not on the
text alone, so a line that appears twice is changed where it was meant to be. If
the draft has moved on - the passage edited away, or a tool's description changed
by hand - the suggestion says it **no longer fits the draft** and can only be
dismissed. Undo refuses the same way once the accepted text was edited by hand: it
would throw that edit away.

A passage moved by hand, or next to a change accepted before it, is still found
while it occurs only once and is a whole line, is at least 40 characters long, or
keeps one side of what surrounded it. A shorter phrase, such as an amount, is not
followed into another sentence: its suggestion no longer fits the draft.

The strip has two tabs, each with a count. **To review** shows every suggestion
still waiting, whole. **Decided** folds each accepted, edited or dismissed one to a
line naming the kind of change - Instructions, a tool description, a setting, a new
skill - how it was decided and what it was for; opening the line shows the change
and Undo. Both tabs group changes by kind. The strip opens on To review, or on
Decided once nothing is left to review.

A newer Improve replaces the waiting suggestions; Verify adds its suggestions to
them instead. Publishing the draft closes them: their decisions are final, and
the strip stops showing them and the rest of what the assistant reported before
the publication, since all of it was about a draft that is now a version. They
stay stored with their decisions. A request still running when the version is
published shows what it finds once it finishes.

A change the assistant proposes that cannot be recorded is not dropped
silently. The strip lists it under **more ideas the assistant did not add**, with
why: the passage it changes is not in the instructions or occurs more than once,
the agent has no such tool, the setting is not one it may change. The worker logs
the same reasons. A passage copied with its quotes straightened, its backticks
dropped or its lines joined still finds the draft's own text.

### Check with evals { #check-with-evals }

**Check with evals** runs a [dataset](datasets.md) against the draft's base - the
latest published version - with every waiting suggestion made, beside that
version in the same [eval run](evals.md#a-baseline-in-the-same-run). A guard can
hold production on an older version; the check never measures against it, so
what the latest version changed is on both sides and never blamed on a
suggestion. When the draft has moved from its base - edits of your own, or
suggestions accepted earlier - the draft itself is the baseline, run fresh rather
than taken from an earlier run, so the suggestions are the one difference; the
estimate prices that side too. The sides are named for what they are, in the
dialog and on the run: "v2 + 1 suggestion" against "v2", or "Draft + 2
suggestions" against "Draft". Nothing is accepted by checking, and the draft does
not change. While a waiting suggestion no longer
fits the draft, or clashes with another, the check is refused until it is
accepted or dismissed: the run measures exactly what waits.

Instead of a dataset, the check can run one of the agent's
[eval suites](evals.md#suites): its dataset, in its environment. The run compares
the two sides as any check does, and once it completes it
also says what the suite would have said: passed, failed or inconclusive, and
why, by the threshold the suite had when the check started. That shows on the
run and beside the check on the strip, worded as the suite's own results are.

The strip states each finished check in one sentence linking its run - "audit-smoke
would fail: breaks “Do you ship to Canada?”", or what it broke and fixed on the
dataset.

The check is not one of the suite's runs: it is in no suite's history and
notifies nobody, and the run's own verdict is what Accept goes by. A skill or
context change checked on a suite of the agent it runs on gets the same.

Each case has a fixed train or holdout assignment, preserved across dataset versions. Dataset settings choose the holdout share for future cases only (50% by default); a skill's own test questions are all held out, and their share cannot be lowered. Suggestion checks measure only holdout cases; an improvement session splits the questions again for each of its attempts, by the share the dataset had when the session started, and measures each attempt on its own held-out part. Both require at least five gradable held-out questions.

Copies of training questions or source evidence are excluded using normalized input and source run identity, including hand-entered and generated cases. Below the minimum, a session stops with `no_data`, or refuses the step that would test too few, and says how many questions to add. The run labels both parts and excluded copies. Ordinary suites and promotion gates still count every case.

An improvement session pins its dataset version, its held-out share and chat evidence identities. A later attempt learns from the training results of its own split, so a question one attempt kept aside may help write the next; new chats, new dataset cases and a changed held-out share cannot change what the session measures. Attempts measured on different questions are compared by what each changed against its own baseline, not by their pass rates.

A later attempt learns from the answers the agent itself gave - its draft's, from the last check's baseline - never from a version that was only proposed, which the draft does not hold: an earlier attempt's, the one a knowledge check measures, or one serving a skill or context file change. Of each earlier attempt it reads the verdict and only how many held-out questions it fixed and broke, never what the attempt changed: every attempt keeps its own questions aside, drawn afresh, so an earlier change may have been written from questions this attempt is measured on.

The criteria an earlier attempt moved are counted only on this attempt's training questions; where its check graded none of them, the helper is told so rather than shown zeros. At most six recent measured attempts are read.

A check counts as the draft's test once the draft is exactly what it checked -
every checked suggestion accepted and nothing else changed - so the publish
dialog reports its verdict; after a further edit it says that test is out of
date. A check measured against the draft itself never counts: it says nothing
of the draft against the published version it would replace. A check sends nothing to a dataset's [review queue](datasets.md#review) by
itself, since nothing was accepted; its run page says so beside **Send failed to
review**.

Each suggestion states the effect it expects. The strip shows it beside the eval
runs that checked the suggestions, so you can compare the prediction with what
the runs found.

## Configuration { #configuration }

Finished Improve sessions show the outcome, saved changes and changed answers together. The first changed answer is open for comparison; regressions appear first. A reused baseline reads its answer from its original run. Skill results show each agent’s outcome beside the changes, and application does not imply every agent improved. Tabs above the result provide **Result**, **Changes**, **Test questions** and **Attempts**. **Analysis** and **Decision** remain in **Session details**; existing step links still work. Decision actions appear only while a decision is available.

**Attempts** opens its first card by default, and **Test questions** opens **Review the questions**. Historical **Changes** uses the full width and omits an empty knowledge section.

Besides the text, the assistant can suggest a change to a few parts of an
agent's configuration. Each one is a suggestion like any other, decided on its
own in the strip, and shown by name: the model, knowledge base, context file,
capability or MCP server it refers to, never an identifier.

| Part | What a suggestion can do |
|---|---|
| Description | Set it |
| Model | Change the model profile |
| Model settings | Set temperature, top-p, max tokens, timeout or parallel tool calls |
| Step limit | Set `max_steps` |
| Capabilities | Add or remove one, or change its settings - only where the settings are about quality alone, such as how much knowledge to retrieve or when to compact; settings that reach a URL, a domain, a connection, a provider or personal data never change, and Subagents are never added or reconfigured. A capability whose tools reach beyond the deployment - the web, a browser or a desktop, a messaging channel or a phone, a mounted service, a native account such as Gmail or Teams, a sandbox, a workflow or another agent - is never added. A safeguard - Guardrails - can only be added: never removed or reconfigured, however the suggestion names it |
| Approval | Make a capability or one of its tools ask first |
| Specialists | Rewrite the description of an inline [specialist](https://vstorm-co.github.io/agenticos/reference/capabilities/#delegation) |
| Knowledge bases | Bind or unbind one |
| Context files | Bind or unbind one |
| MCP tools | Change which tools of a bound server the agent may call |

Nothing else is a suggestion at all: eval suites and their thresholds, datasets,
budgets, observability and a pinned delegate are never changed by the assistant.
**Edit** works on a single value or a text - a setting, the step limit, a
description; anything else is accepted or dismissed as suggested.

### Widening access { #widening-access }

The assistant may suggest giving the agent more to reach: a capability, a
knowledge base, a context file, more MCP tools. Such a suggestion is marked
**Adds access** and names each thing it adds. It never widens what runs without
a person:

- A capability it adds arrives with each of its tools that changes something set
  to ask for approval, whatever the suggestion itself set them to.
- Allowing more tools of an MCP server makes a binding that asked for nothing ask
  for approval of the tools that write. **Undo** puts the tools back and leaves
  them asking: lowering the approval again is a person's decision. For a server
  each person reaches through their own account, a tool the assistant cannot see
  described counts as one that writes.
- Approval only tightens: a suggestion can make a capability or a tool ask first,
  never stop asking.
- A capability it adds sets only its settings, and approvals that make its tools
  ask first: never another name or description for a tool, which the agent's
  model would read, a key, or a binding switched off. A suggestion carrying any
  of these is not recorded, and one stored before is refused at **Accept**. The
  card shows the whole binding it writes, with every character that draws
  nothing or reorders the text around it written out, such as `\u{202E}`.
- A capability whose tools reach beyond the deployment is never added: it is
  listed under **more ideas the assistant did not add**, to add in the Builder,
  where its limits are set.
- Adding back a capability the published version binds and the draft no longer
  does is judged as a change from the published binding: a binding switched off
  is not switched back on, its settings change
  only where they are about quality alone, a safeguard's never, and none of its
  tools asks for less approval than before.

A suggestion that binds a knowledge base, a context file, a model profile or an
MCP server, or lets the agent call more MCP tools, is accepted only by somebody
who could make that change by hand: accepting it as anybody else is refused, as
the Builder would refuse it.

### A change of model { #a-change-of-model }

A suggestion to change the model says what one run would cost on each model,
priced from the agent's recent runs, platform work not counted. Priced from fewer
than five, it says it is a rough estimate and from how many runs.

A change of model is accepted only after it has paid off. **Accept** stays
disabled, and says why, until a [check with evals](#check-with-evals) of exactly
what accepting leaves - the draft with every suggestion still waiting made - has
run on that model and found no confirmed regression. Dismissing another
suggestion or editing the draft makes the last check out of date, and a new one
is needed.

A check that left a case undecided - nothing graded it, or the provider or a
scorer failed on it - or reached no verdict holds it back too: grade the answers
or run the check again. So does a check the agent crashed on: fix what failed,
then run it again.

## Skills { #skills }

A skill is improved on its own page under Skills. **Improve** there opens a
session for the line on screen, in the same five steps as an agent's, and checks
the change on every agent of that line before anything is applied - see
[Improving a skill](skills.md#improving-a-skill).

Applying a skill change is live: every agent following the skill's line reads the
new body on its next run. So a skill change goes live only through a
[check on every agent of its line](skills.md#checking-a-change-on-every-agent):
each one's published version answers with the skill as it is and with the
change, and the change is applied from that check's result. A change written
against an older version of the skill is refused once somebody has changed the
skill since.

## Context files { #context-files }

A [context file](context.md) is improved from its editor on the Context page,
from the runs of the agents that read it. What the assistant suggests is a new
body, and it waits above the list on that page with its rationale and evidence,
and with the agents bound to the file - as far as you may see them. One change
waits for each file at a time.

Applying it is live, as for a skill: every agent bound to the file reads the new
body on its next run. So **Check with evals** is the first action, on an agent
that uses the file, with only the file's body different, and **Apply** says
before you press it which agents and environments the change goes live for,
which eval suites it queues and which guards check it only at the next
promotion. Applying tells those agents' owners. A file edited
since the change was proposed cannot have the change applied: compare the two
and edit the file by hand, or ask the assistant again.

The assistant never proposes the body as it stands, and a new request rewrites
the change already waiting. Apply and Discard name the version of it you read,
and are refused once it changed since, for a skill change as for a file.

## Describing a new agent { #describing-a-new-agent }

The create dialog’s **Create with AgenticOS** action opens a new chat with AgenticOS, with a request to build an agent written into the message box and nothing sent. Describe what you need in that conversation; AgenticOS asks before creating an ordinary draft. **Make an agent of this** and **Make a skill of this** under a chat turn, and the agent cards of suggestions and setup proposals, open the same chat with their request written in.

## Cost and budget { #cost-and-budget }

Improve and Verify say what they would read and cost before anything is spent,
and start on a second click. The assistant has its own monthly budget, five
dollars when it is created, which an editor of the agent can change. A request
that would cost more than the assistant or the organization has left is refused
before anything is written.

On the dashboard, the spend line names what the assistant cost **on
improvements**, apart from what evals cost.

Activity retention keeps the combined cost of a session’s deleted paid runs, without keeping their questions or answers. Removing old activity never restores the spending limit. New checks and retries add to that retained amount; cancellation still leaves already incurred costs visible.

## Access { #access }

| To | You need |
|---|---|
| Start Improve or Verify on an agent | `runs:view`, edit access to the agent, and use of the assistant |
| Improve a skill | `runs:view`, edit access to the skill, and use of the assistant |
| Improve a context file | `runs:view`, `context:edit` on the file, and use of the assistant |
| Accept, dismiss or undo a suggestion | `runs:view` and edit access to the agent |
| Accept a suggestion that binds or reaches something | Also the access to bind it by hand |
| Apply or discard a skill change | `skills:edit` on the skill and `runs:view` |
| Apply or discard a context file change | `context:edit` on the file and `runs:view` |
| Check with evals | What an [eval run](evals.md#access) needs, and edit access to the agent; for a skill or context file change, edit access to the skill or file and run access to the agent it is checked on |

Grants count: a member with an edit grant on one agent may improve that agent,
when their role also holds `runs:view` - an Owner, Admin, Builder or Operator.
Members and Viewers hold no `runs:view`, so a grant alone does not let them
start or read a session.

If an API request selects a helper agent, you need both view and run access to
that helper. A missing or inaccessible helper returns `404` before its settings
are read or a model is called, as it does in skill Improve.

## Availability and cost { #when-ai-assistance-is-off }

Availability follows resource access, model readiness and budgets. There is no organization AI-assistance switch. Paid work requires explicit start; accepting or dismissing an existing proposal calls no model.

## Background improvement sessions { #background-improvement-sessions }

An improvement session goes one step at a time and waits for a person between
steps; it never accepts, publishes or promotes. Post a dataset or suite to
`/agents/{agent_id}/improvements/estimate`, then post the same target with
`budget_usd` to `/agents/{agent_id}/improvements`. The budget caps the whole
session. Starting pays only for reading what went wrong: the session sorts the
bad answers, groups their misses into knowledge [topics](knowledge-gaps.md#topics)
and stops after **Understand** with the status `waiting`.

From a stop, post `budget_usd` to `/{run_id}/continue/estimate` for the price of
the step that would start, then post that quote with `confirmed: true` to
`/{run_id}/continue`. After **Understand** the next step writes the changes and
stops again after **Changes**. There, `PUT /{run_id}/selection` with `hunk_ids`
chooses the changes to test and `PUT /{run_id}/changes/{hunk_id}` with
`edited_text` tests a wording of your own instead of the helper's; both are free.
The next step then tests the chosen changes.

A price that moved since the quote
is refused with the new one, to confirm again. A step that does not fit what is
left of the budget is refused and the session keeps waiting: raise `budget_usd`
and estimate again. A started step is allowed to finish, and actual costs remain
visible even after cancellation.

The test runs on its own: the agent as it is and the changed one answer the same
questions, and an inconclusive comparison is asked once more within the test's
price. An answer the model provider timed out on or failed is first asked again on
its own, once, in the same test, when what is left of the budget covers it, so a
few lost answers do not repeat the whole test. It ends at the result: `ready` when the attempt made the agent better, its
changes then the waiting suggestion batch, and `stopped`, with the verdict as the
reason, otherwise.

Replacement answers are priced per model from the check's frozen per-case estimates, including the judge, while reserving the confirmation reruns. Costs, tokens and latency include the failed try. Older checks without frozen arm prices leave lost answers incomplete instead of guessing a retry budget.

No attempt starts by itself. **Try again** is the same
`/continue` from the result, with an optional `note` the helper reads beside the
evidence; the attempt writes new changes and stops after **Changes**, since
**Understand** is read once per session. A session makes at most three attempts
within its budget. Two unchanged results in a row, or an inconclusive one and its
repeat, show on the result as a hint that another attempt is unlikely to help, not
as a stop.

A note that quotes a question the new attempt is measured on is refused, on
`note`, and so is one in a skill's session that quotes a question its next check
may grade: the helper would read what the check then measures. The comparison
ignores case and spacing and catches a copy, not a paraphrase, so the Architect
is never handed the text of a held-out question in the first place. Only questions
the caller may read are compared: refusing a note over one they cannot read would
confirm a guess.

Whoever may start a session on the agent - edit access, `runs:view`  - may take its next step, try again, or confirm one of its paid checks: of chosen changes, of a knowledge draft, or of what each change did. The session records who did,
and the steps after it run with that person's current permissions and credential and are logged under them,
so a session the Architect started can be taken further in the console.

The worker
checks the draft, latest publication, scoring and suite pin before each
transition: changed inputs make the session stale at once, and lost authority
stops it.

A session waiting at a stop, stopped or failed is also made stale as soon as its agent or test set changes under it; a ready one, whose draft moves while its candidate is decided in the Builder, closes only after its week. A session left at a stop or at its result for seven days closes as stale,
with the reason `expired`. An agent has one open session at a time - queued,
running, waiting, ready, stopped or failed - so starting another answers `409`
until the open one ends. The creator or an organization administrator can post to
`/{run_id}/cancel`.

Stopping does not require `runs:view`. Without it, the response contains only `id` and `status`, with no budget, dataset, progress or error metadata.

The person who took the last step is notified at each stop and each end: the
analysis read, changes ready to review, a checked result, stopped, failed or stale,
decided outside the wizard, and a finished knowledge or attribution check. Read the
collection or an individual session to follow its stored timeline, child IDs,
verdicts and costs; an open session page follows each stage through live change
events.

Every attempt keeps questions of its own aside. The test questions are split again
for each attempt - the dataset's share of them, drawn from the session and the
attempt, so one attempt always draws the same ones - and the split is frozen when
its test starts: the repeat of an inconclusive comparison, a test of chosen
changes, individual-change checks and a knowledge draft's check all measure on it.

The questions an attempt's test can measure - gradable, asked once in the set, and no copy
of the session's evidence - are kept aside first, so a copy of the evidence takes
a place only when too few are left.

Each attempt needs at least five gradable questions kept aside. **Try again**
checks that before anything is spent: when the session's questions cannot give a
new attempt five, it is refused - they are fixed when the session starts, so the
way on is to end it and start one with more. A step that would still test fewer
is refused with how many to add, and its stop says so in `next_step_blocked` - in
the session, the list of sessions waiting and the notification.

Each attempt's `held_out` in the session says how
many questions it is measured on: counted by its check, before that by the
analysis or its draw. The start's estimate gives the first attempt's `held_out`
before the session exists, counted as its analysis will count it.

A session whose **Try again** would be refused says why before anyone presses it,
in `try_again_blocked`: `nothing_to_learn` when no answer the next attempt would
read still fails, or `missing_holdout` with how many more questions another
attempt needs. Nothing is priced to tell.

The helper reads the answers to
an attempt's other questions, never the ones kept aside. Since attempts are
measured on different questions, the result compares them by what each changed
against its own baseline - newly fixed minus newly broken, over how many questions
it kept aside - and an attempt's pass rate stays in its details. The best attempt
has the best verdict, then the largest such change.

After the result, `/{run_id}/rounds/{number}/select` makes a measured attempt the
waiting candidate, after checking the current base and access. Optional
attribution has its own `.../attribution/estimate` and `.../attribution` actions.
Starting requires `confirmed: true` and the reviewed `estimate_usd`; a higher fresh
estimate is refused. It tests each pending change alone against the same base and
the attempt's questions. Costs count against the session budget. Attribution does
not accept, publish or replace the attempt's combined verdict.

### The Improve wizard { #the-improve-wizard }

Open **Improve** from the agent’s **Evals** toolbar, from the **Needs attention** badge on the agent list, from the dashboard card or from the agent’s **Knowledge gaps** tab. When the current published version had answers rated down or failed runs in the last 30 days, Improve carries an attention dot. The dashboard card **Improvements waiting for you** lists sessions waiting for a decision.

The same dot marks the agent's tabs that hold something waiting for you. **Evals** carries it for those reasons, a failing suite or an Improve session waiting for you, and **Knowledge gaps** for open gaps; hovering the tab, or a screen reader, says why. An agent marked **Needs attention** on the agent list or the dashboard card opens on its **Evals** tab.

Every **Improve** opens the agent's open session - working, waiting for you, at its result, or stopped or failed - and starts a new one once that session is kept as a draft, published, discarded, cancelled or closed, after which it stays in the agent's [improvement history](#improvement-history). **End it and start a new one** beside an open session ends it first.

A session lives at `/agents/<agent>/improve/<session>`; the page can be closed and reopened while work continues. Each screen asks for at most one decision, names who decided what on it, and keeps advanced options under **Show details**. Each screen leads with figures and small charts, every state marked with an icon as well as a colour; full answers, quotes and reasons wait in cards that open. One line above the steps gives the session's state - **Working** while a step runs, and at a stop what it waits for: **Waiting for you: look at what went wrong** or **Waiting for you: review the changes** - and what it has spent of its limit.

A step opens once it has work to show or a decision to ask for; the page follows the step the session is on, and after you open another one, **Go to the current step** brings it back. At a stop the footer holds the next step with its price, for example **Next step: write the changes · about $0.04**; nothing is spent before you press it. When the price moved since it was shown, the footer says so - **The price changed to about $0.05. Press again to go on.** - and when the step costs more than the session has left, it offers to raise the session's limit right there.

**Start.** Improve opens a dialog over the Agent Builder. Choose the dataset in the main form; the agent's own test set is selected when available. Feedback counts summarize the evidence. Without a suitable set, **Write test questions for me** estimates creating questions from rated answers and topics without examples before anything is written. When the dataset has guidance for the improver, the dialog shows it with who last changed it: a member by name, and somebody who has left as a former member.

The analysis cost and whole-session spending limit appear before **Start improving**. Each later step has its own estimate and waits for your decision. **Show details** holds the spending-limit input, question distribution, today's test and a link to the dataset's helper settings. The running session opens its own page after you start. Closing the setup dialog returns to the agent; existing `/improve/new` links open the same dialog.

1. **Understand.** One sentence and a bar count the problems to fix in the agent or its skills and the information missing from the knowledge base; once an attempt has been checked, a line names the still-failing criteria the helper put down to a skill, which are fixed in the skill rather than in the agent's instructions. Examples whose misses joined one knowledge gap topic form one card, and so does a question asked both as a test question and in a conversation. A card shows the question and opens to the answer, the comments, how a test answer was graded - the grade the judge gave each criterion, and whether each rule was met - and why it counts: the grades it failed, how a person rated it, and why the classifier put it there. Answers rated up, or in which the classifier found nothing wrong, are sorted under **Not a problem to fix** automatically; nothing on this step is set by hand. An answer whose topic a document has covered since counts under **Already in the knowledge base**, with that document and the day it was added: nothing is left to draft for it. The session always stops here; **Next step: write the changes** asks the helper for changes.
2. **Changes.** How many changes were proposed and how many are included, then each change as a diff with Should fix, Why and Based on folded under it. At the stop each change has **Include change N in the test**, of which at least one stays ticked, and **Change the wording**, which tests your wording instead of the helper's: the change is then marked **Reworded by you**, and **Back to the proposed wording** undoes it. **Next step: test the selected changes** starts the test, priced at the most it may cost, with what it most likely costs beneath - one test asking again about half of the held-out answers it may, without the repeat an inconclusive result gets; while it runs, the list can be read but not changed. Knowledge drafts form their own column, holding the drafts somebody asked for. When no change was found, the screen lists what each attempt tried.
3. **Check.** The agent as it is today and the changed one answer the same questions in one test, each with a bar of how far it has got; answers from a test run before the session started fill today's bar at once. Then the stages, each marked done, running or not started: asking, grading, and re-asking the answers whose result changed. The test runs on its own and the result opens when it is done. **Open the full check** leads to the eval run.
4. **Result.** What the session came to comes first, in sentences built from the verdicts - which attempt made the agent better, or that none did and which made it worse - with the topics missing from the knowledge base and why the session stopped. A question passes only when every criterion it is graded on does, so an attempt that fixed one criterion while others still fail flips no question: its verdict is **Better on criteria**, the sentence names each criterion with how many held-out questions passed it before and after - *Attempt 1 made Quote Builder better on 1 criterion: price break 9/40 → 40/40* - and then the criteria still failing, with the skill the helper put each one down to - *No additional question passes yet, because other criteria still fail: validity (skill “Quote rules”)*. Such an attempt is a checked candidate like a better one. One that made a criterion worse while no question broke is **Worse on criteria** and named the same way, and a better attempt that also made a criterion worse says so beside its fixes. Criteria are counted by [family](evals.md#a-flip-is-confirmed-before-it-counts), so every case's check of one thing moves together. A family the helper put down to a skill that got worse does not make an attempt worse: the sentence says the agent now follows the skill more closely and that the skill is the one to fix. An attempt that broke questions still names the families it made better, so the part that helped can be kept by trying again with a note. The figures add **Criteria passed**, how often the criteria passed before and after on the held-out questions, and **Still held back by a skill**, how many still fail because of a skill and which. Both count a criterion's move only when asking again confirmed it, as for whole questions; once decided, it says which attempt was published as which version, or kept as a draft. Under **What you can do** sits one primary action: **Review and accept the changes** when a checked candidate waits, **Try again** while attempts or budget are left, **Draft the ones you need** when only knowledge is missing, and otherwise **End without changes**, beside **Start a new session** and a hint to add test questions where the agent answers badly. A failed step offers **Retry this step within the spending limit** first. With two attempts or more measured, **Which attempt to keep** lists them with the kept one ticked; choosing another asks for **Keep attempt N**, and an attempt that was not better first says what accepting it costs - the questions it broke, the criteria it made worse, or that it brings no measured gain. A decided session lists them without the choice. **Try again** takes an optional **Note for the helper** - what to change or keep - and its price before it starts; the new attempt stops at **Changes**. A step stopped because whoever took it lost the access it needs offers **Continue this step with my access**, to anyone who may start a session. Then the figures: newly fixed and newly broken count only changes confirmed by asking again, with the ones not confirmed yet in small type beneath - changed once, but not the same way when asked again, and the count of topics missing knowledge leads to their list. Each attempt is one closed row - its verdict, what it fixed and broke against its own baseline out of the questions it kept aside, how many criteria got better or worse, what writing and testing it cost - the session's total, analysis included, sits above the list - and the best attempt marked - or, when a person chose an attempt that was not better, marked as chosen. Every attempt keeps aside its own questions, so attempts are compared by their change rather than by their pass rates, which appear only in a row's details. A row opens to the bars of questions handled well before and after, a table of every criterion with its passes before and after and its confirmed change, the cost per answer when it moved, and each changed question with its answers before and after; a change the repeat answers did not confirm waits under **Not confirmed yet**, marked only possibly fixed or possibly broken. A bar is green or red only for a change confirmed by asking again; otherwise it stays grey, and a difference of one question, or bars pointing in opposite directions, is called within noise. Under **Show details** in the row: **How we measured it**, one sentence saying how many questions the helper saw and how many were kept aside to decide the result; **Which change helped?** when the attempt made two changes or more, with what testing each on its own costs; and, only when the session has a draft to test, **Check whether the draft would help**, as if search found it or through real search. When the checks were noise - answers graded both ways when asked again within an attempt, or today's version scoring differently between attempts on the held-out questions they shared - and no attempt was better, the card says first that the test cannot tell a better version from a worse one, offers what makes it reliable - yes-or-no grading criteria instead of a scale, a rule for length and format instead of the judge, more questions up to about 30 kept aside, a stronger judge model - and lists the questions graded both ways with each attempt's grades. Beside a better attempt it only notes the noise. Attempts that shared fewer than five held-out questions are not compared for noise, and the card says so. Two attempts in a row that changed nothing, or could not be graded reliably, earn a hint that another will probably not help; the session never stops on its own before its attempt limit, and the card names that limit only once it is reached. See [when the grading itself moves](evals.md#a-flip-is-confirmed-before-it-counts) and [how steady the answers are](evals.md#how-steady-the-answers-are).
5. **Accept.** Figures for what the new version fixes, breaks and costs per answer, and how many questions it was tested on, with the cost per answer compared with today's version on the questions kept aside. Below them the change being accepted, as it was measured - a person's wording marked **Reworded by you**. An attempt that was not better repeats the warning from the result, leaves the automatic check unticked and makes **Keep as draft** the first choice; an attempt better on criteria is not called that, and repeats what it fixed and what still fails instead. The topics this session found still missing from the knowledge base are counted - with how many have a draft ready to add and how many a draft out of date - and listed with their questions. A session drafts none of them: each offers **Draft** with the most one draft costs, says **Drafting…** while it is written, and once drafted offers **Review and add** or **Not now**, which sets it aside for the session (`PUT /{run_id}/topics/{topic_id}/later`). Each place people use the agent says whether it switches at once, after its automatic check passes or stays on its version. Then **Publish version N** or **Keep as draft**. When the draft held edits before the session started, the step says that publishing releases them too, unmeasured, and **Publish** waits until they are confirmed as well. A confirmation holds for the attempt on screen, as measured: once another attempt is chosen, or a review judges it again, it is cleared. Either ends the session, and this step then says what was decided, by whom and when, with a link to the version and the change in the wording that was accepted; **Changes** then lists every attempt. With nothing to accept, the step is skipped.

A link to a step that no longer exists - `?step=testSet` or `?step=today` - opens the step that took its place, **Understand** or **Check**, without adding a history entry.

A failed proposal or eval can be retried explicitly with `/{run_id}/retry`; repeated clicks do not create another child. Automatic job retries never repeat a paid call. Human decisions update the session to accepted, published or rejected. The confirmed `/{run_id}/finish` action accepts the selected checked changes, in a wording of your own where you gave one, and optionally publishes in the same transaction.

Finishing names the attempt the person reviewed - `attempt` and that attempt's `candidate_spec_hash` and `result_hash` from the session's `iterations` - and is refused with `409` when the session holds another attempt, measured it again, or a review judged its result again: read the session again and review it. A session whose draft held edits before it started reads `unmeasured_draft_edits`; those edits are on both sides of every check, so no check measured them, and publishing needs `publish_unmeasured_edits` as well.

A session kept as a draft is finished: publish the draft with the agent's own **Publish**, and when that version is the one the session measured, it is recorded on the session. A newer request or session replacing its suggestions leaves it kept as a draft, since its changes are still in the draft; discarding the draft ends it as rejected. Finishing can set up a publish-triggered suite with zero allowed regressions. Normal permissions and publish validation still apply, and guarded environments wait for their checks. Changes edited after their test must be tested again.

The session estimate includes sorting bad chat answers and failed training answers against writable knowledge bases bound to the agent, and grouping their misses into [topics](knowledge-gaps.md#topics). It includes no drafts: a draft is written only when a person asks for one, and is paid as that run. Each step checks its complete estimate again before starting. Only frozen, unerased source chats and the training answers the session learns from reach classification or grouping; a training answer missing knowledge also remains agent evidence, and held-out text never reaches these helpers.

A failed training answer that misses only keys none of the agent's sources holds, by the agent's [key coverage](datasets.md#key-coverage) report for that dataset, counts under missing knowledge rather than as the agent's fault. The helper reads which keys those are, by label, and that the user must supply them: no change to the instructions can.

A failed classifier is shown explicitly, leaves the source conversations available, and the session still stops at **Understand**. A session needing only knowledge stops and lists the topics missing from the knowledge base, to draft the ones you want, without creating an empty agent version. A draft goes stale once a document is added to the knowledge base after it was written, and **Redraft** writes it again (see [Drafting the missing content](knowledge-gaps.md#drafting-the-missing-content)). Checking a draft still requires its own estimate and confirmation; adding content remains a separate human decision.

A human review decision and its withdrawal recompute the current measured attempt in the same transaction as the test and suite results. The selected attempt and its spend remain unchanged. Earlier measurements and individual-change checks cannot replace the current combined verdict. No new model call, publication or environment move follows a review. If the original requester can no longer read the comparison, the cached attempt becomes inconclusive instead of retaining a green verdict. Live dataset events refresh the test, suite, session and environment views.

The step bar distinguishes completed work, running work, steps needing your decision, skipped work and steps not started. Select any step to inspect it; this does not start a paid action. Reopening a session shows its current work, while the bar keeps each step’s recorded state. On a phone the current step and its status appear below the markers.

**Raise the limit and continue** appears where a priced step did not fit. A fresh complete estimate and confirmation come before more spending; the sources, pinned questions and attempt cap remain unchanged. Retrying a failed step stays in the same attempt. A resumed test reserves only its remaining measurements, including any remaining inconclusive repeat.

**End without changes** on the result, **Discard** on other steps, confirms dismissing only this session’s pending proposals. It leaves other batches alone and refuses to undo an applied change. Quotes announce no write; confirmed decisions refresh open agent pages.

#### Improvement history { #improvement-history }

The agent's **History** tab lists its improvement sessions, newest first: when each started and who started it, how its chosen attempt measured, what was decided and what it cost.

A finished session - kept as a draft, published, discarded, cancelled, or closed because its starting point changed or nobody took it further for seven days - opens its wizard to be read: every step and its details can be opened, and nothing can be changed or paid for. Its last step says what was decided, by whom and when, lists the changes it measured as they were decided, says what became of each knowledge document it drafted and whether an automatic check guards the agent.

A session waiting for you, at its result, stopped or failed is still open: **Improve** and its entry in the history take you back to it, to take its next step, raise its limit and continue, choose an attempt, retry the failed step or discard it.

The API answers any change to a finished session with `409`, except repeating the cancel or discard that ended it. `GET /{run_id}/changes` reads the changes its chosen attempt measured. Reading a session needs read access to the agent and `runs:view`; changing or starting one also needs edit access to the agent. Its changes, and the suggestions it leaves in the Builder, are written from the dataset's questions, so reading them also needs read access to the dataset.

#### Asking the Architect { #asking-the-architect }

The [Architect](https://vstorm-co.github.io/agenticos/console/#the-assistant) reads an agent's sessions, test runs and
test questions, and explains a result in plain words: what an attempt fixed and
broke, whether a change was confirmed by asking again, and how the held-out
questions moved. It links the wizard rather than retelling it.

At each stop it says what the session found, what the next step does and what it
costs. It starts a session, runs its next step, tries again, chooses an attempt,
accepts, publishes or ends a session only when you ask; a session it started can
be continued in the wizard, and the other way round.

Asked what to do, it recommends one step and asks first. Every change it makes
waits for your approval on a card, after one sentence saying what and why;
starting shows what the analysis costs and the spending limit for the whole
session, and every later step shows its own price. It calls the wizard's own
actions as you, so the same checks apply: a changed agent refuses the
acceptance, a guarded environment waits for its check, and the audit log records
you, with the Architect's credential named beside you.

### Searching many variants { #searching-many-variants }

A session can search many versions of the agent's instructions instead of asking
for one proposal per attempt. Choose **Search variants** when you start Improve,
or post `mode: "search"` with `search` settings to the estimate and the start.
Search needs at least ten training questions in the dataset. With fewer, the
option is off and the API answers `422`.

After **Understand**, the next step runs the search. The helper writes a few
complete versions of the instructions at a time. Each version answers the same
draw of the attempt's training questions, and its answers are graded. The helper
then writes the next versions from the best ones and the questions they still
fail. The search never reads the questions kept aside for the check.

The search ends at its own budget, at its variant limit (`max_variants`, 40 by
default), or after rounds that find nothing better (`patience`, 3 by default).
The best variant that beats the current instructions comes to **Changes** as
ordinary changes, and its check, result and acceptance work as for any attempt.
A score from the search is the share of required checks passed on training
questions. It is not a verdict. At **Changes**, before the check,
`PUT /{run_id}/search/choice` with `variant_id` brings another of the three best
variants instead. When no variant beats the current instructions, the session
stops with `no_variant`.

The search has its own budget, `search.budget_usd`, inside the session's limit,
and the start estimate adds it and the check of the variant it finds to the
total. A variant starts only while its estimate, with what its longer
instructions cost to read, fits what is left. Each answer
is capped at twice its share of that estimate, so the search can go over its
budget by at most the one variant it was scoring. The session shows what the
search spent apart from the rest.

An answer's cap also covers what the variant's longer instructions cost to read,
and an agent whose past answers cost nothing is capped at the price of an
unpriced case. An answer stopped at its own cap counts as not answered for that
variant; only a spent search, session or monthly budget ends the search.

A scoring unit stops starting answers before its job's time runs out, cuts an
answer still going just before the job would end, and keeps what it answered; the
next unit asks the rest, so each question is paid for once. A kept answer to a
question erased since is dropped with it.
Before each unit the search checks that whoever is acting still has edit access
to the agent, `runs:view` and the right to run the dataset, and otherwise the
session stops as its next step would. A note given with **Try again** reaches the
helper that writes the variants too.

Only someone who could start the session - with edit access to the agent,
`runs:view` and the right to run the dataset - reads the variants' text, which
is written from the dataset's questions; anyone else sees the counts. A question
a variant could not answer or have graded counts as failed.

A round of proposals the model does not answer - the provider refused, timed out
or was unreachable - is asked again, up to three times; then the search ends
because the helper could not write more variants, with what the failed rounds
cost counted in its spend. A search with no progress for an hour fails as
stalled and can be retried.

By default the dataset's judge grades the variants on its own model;
`grading_model_profile_id` grades them on a cheaper or local model instead. The
check after **Changes** always grades with the dataset's judge. A variant's answers
are not eval runs: they appear neither on the Evals tab nor in comparisons, and the
session shows what they cost.

The search's jobs run one at a time per organization, without taking the slots of
eval runs, and a skill's search shares that one slot. A skill's body is searched the
same way, with one agent of its line answering: see [Searching variants of a
skill](skills.md#searching-variants-of-a-skill).

### Proposing a new skill { #proposing-a-new-skill }

The assistant can propose **Worth creating a skill** when a reusable procedure appears in at least three distinct evidence answers. Each supporting passage must occur in the answer itself; reader comments alone do not establish a repeated procedure. The card shows its name, description, full body, rationale and verified evidence. A check binds a temporary skill to the candidate only: no skill row or published version is created.

**Accept** creates the private skill and binds it to the agent's draft in the same transaction. It requires `skills:create` as well as edit access to the agent. Without creation permission the proposal remains readable and testable, but Accept explains why it is disabled. **Dismiss** creates nothing. **Undo** removes the binding and keeps the independent skill; accepting again reuses it only while its name and body still match. Skills contain written know-how and grant no tools. Additional tool access needs separate policy-checked proposals, with writing tools requiring approval.

A procedure drawn from fewer than three distinct answers is not proposed as a suggestion. It waits in **To review**, under New skills, with its full text. **Dismiss** moves it to **Decided**, and Undo brings it back. **Create skill** opens a preview: the name, description and body can be edited, and a warning says how many answers it is based on. **Create skill** in the preview creates the skill in the library and binds it to the agent's draft, never to a published version. It needs the same permissions as Accept and makes no model call. A second click returns the skill already created.

The estimate reserves the full proposed body for each candidate answer and its confirming reruns, in addition to the historical per-answer price.

### Improving a skill { #improving-a-skill }

A skill that several agents read is improved from its own page, one line at a
time, as [Improving a skill](skills.md#improving-a-skill) describes.

### When the fault is in a skill { #when-the-fault-is-in-a-skill }

Other agents may read the same skill, so agent Improve never changes one. The helper reads the agent's skills: each one's name, description and version, and the full text of those the evidence used. When the runs show that a skill is wrong, the helper reports the problem for that skill. It does not write the skill's text into the agent's instructions. The estimate counts the skill text the helper reads.

A change that repeats a 200-character passage of a bound skill is refused, and so is a new skill with a bound skill's name or text. A reported problem is kept only when it names one of the agent's skills and quotes a run that used the version the agent reads now; quotes from other runs are dropped from it. A run served an older version, or another fork, is not evidence against the text the helper reads.

A criterion is the skill's only when a line of the skill states the wrong value or rule, so the agent could not fix it without contradicting the skill - *Quotes are valid for 30 days* against a criterion asking for 14. The helper copies that line with the problem, and the problem keeps the criterion only when the skill's text holds the line, whitespace, list markers and case aside.

When the skill is only silent, or only says not to add other sections, and the facts the criterion needs are in the agent's instructions, context or knowledge, the criterion stays the agent's: the helper proposes the agent change, and may still report the skill problem as advice. Only the skill's own criteria are set aside by the verdict and counted under **Still held back by a skill**.

The Changes step lists these problems under **Belongs to a skill**. Each card shows the problems with their quotes, and how many agents read the same line of the skill. **Improve X** opens the skill's own Improve, with this session's problems as its starting evidence. If the agent follows a fork, that Improve works on the fork; a pinned agent's problems go to main. Without edit access to the skill, the card says to ask someone who has it.

A problem is handed over only when the skill's check will grade none of the answers it quotes: a problem that quotes an answer to a question stored in its dataset's held-out part, or to any of a skill's own test questions, is not handed over at all, since its wording was written from that answer too. So the skill's helper never reads what its check then measures, and the skill's session says how many problems were left out (`seed_withheld`).

The failed training answers this session read that used the skill count as the skill's evidence too: test questions from the stored training part of the session's own dataset, which a skill check never measures on. A skill's Improve started this way no longer needs chat answers rated down to begin; a caller who may not run that dataset reads none of those answers.

When the agent is behind main, an **Update to vN** or **Catch up the fork** card opens the skill's page. If the skills cannot be read, the section says so instead of disappearing.

### Checking a knowledge draft { #checking-a-knowledge-draft }

In a finished session, choose a draft and independent questions about its topic. The estimate and confirmation are separate from accepting the agent changes. The test compares **A**, the selected agent changes, with **B**, the same changes plus the draft. Its result appears separately and says **assuming search finds this passage**: this stage injects the passage as context and does not test retrieval.

Training cases, source conversations, source turns and normalized copies of source questions are excluded. At least five independent, gradable holdout questions are required; otherwise the draft **cannot be measured** and no paid check starts. The complete quote includes both variants and confirming repeats, counts against the session limit and is bound to the current draft and selected questions.

**Unsupported — verify the facts** means the draft has no surviving source document in its knowledge base. A passing answer test does not prove its facts. Use the existing topic review dialog to check the passage and explicitly add it. Checking creates no context file or knowledge-base document and publishes nothing. Suites depending on the knowledge base still run after a person adds a document.

Temporary bodies are cleared when a check ends or its draft changes. Changed drafts invalidate the old verdict. Erasing a source person's data also clears derived test answers, scoring explanations and model manifests. A cancelled session cancels its knowledge checks too. These checks keep their paid cost after cancellation or erasure.

The draft records every input question as a fingerprint, including uncited inputs. Old drafts without complete provenance cannot be measured; write a new draft first. These fingerprints and source run identities are cleared with the draft during erasure.

#### Checking real retrieval { #checking-real-retrieval }

Choose **Test whether search finds it** to compare A against B with a retrieval-only overlay instead. The draft is embedded on the knowledge base’s selected model and added to its query candidates only during that run. Tenant restrictions, document allow-lists, business filters, ranking and final result limits still apply. No vector table, document or context file is created. Temporary content is removed even after failure or cancellation.

A new fix counts as demonstrated only if the draft reached every confirming candidate answer through the final search response. Otherwise the verdict is inconclusive, even when the grader liked the answer; the actual answers and grades remain visible. A search failure cannot become a success because the model ignored the tool error.

The estimate includes extra embedding searches and their confirming repeats, and each candidate answer's frozen price carries its share of them, so an answer under way or replaced reserves its searches too. An unavailable or unpriced embedding model refuses the check before paid work starts. A person must still verify the facts and explicitly add the document.

Manual tests and test-question generation notify their requester when they finish, including failures. Repeated job deliveries do not duplicate the notice. Suite and improvement child tests use their parent notification instead. Preferences for these events live under **Settings → Notifications**. Open test and dataset pages refresh through the live change feed after the outcome commits.

The wizard’s Understand step shows the bounded source sample, recorded cause, answer, reader comments and a conversation link. Unknown causes stay explicitly unclassified. The Test set step reads the session’s pinned question version, with training and held-out questions identified. Today shows the baseline only after a successful completed check; partial or failed checks never appear as a measured baseline. Source previews require `runs:view`, recheck current knowledge-base visibility and redact credentials in every text field.

The evidence the helper's model is sent - questions, answers, reader comments, tool-call arguments and errors - is redacted the same way before it leaves, so the quotes a change keeps are redacted too. Quotes and summaries kept before this redaction are redacted again whenever they are read.

Anything a suggestion would write that quotes a credential - instruction or skill text, a tool's name or description, a field's value, a new skill, a proposed context file or skill body - is shown redacted and marked `contains_credential`, and Accept, Apply or a check of it is refused. A suggested passage can be edited and accepted without the credential; a proposed file or skill body is discarded and the change made by hand. The console says so beside the change and holds those actions - Accept, Apply, the check, and choosing the change in Improve's Changes step - before anything is sent.


The Accept screen names the next version and repeats the selected round’s measured result. The automatic-check offer appears only when the agent has no suite. Publishing records the version identity and number on the session, so reopening Done links to that publication even after a later publish. Old sessions without this pin show their stored state without guessing a version. A failed suggestions read offers a retry; replaced suggestions are unavailable rather than indefinitely loading. Guarded followers wait for their checks and pinned environments stay on their current version.
