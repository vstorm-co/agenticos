---
title: "Eval runs"
description: "An eval run answers every case of a dataset with an agent version or its draft, scores each answer, and compares the result with a baseline."
---

# Eval runs

An **eval run** has an agent answer every case of a [dataset](datasets.md)
version, scores each answer the way the dataset's
[scoring](datasets.md#scoring) says, and keeps what happened. It answers the
question a person editing an agent actually has: did this change make the agent
better, worse, or neither - and what did it cost.

A run is made of four choices: the **agent** and what of it runs (a published
version, or the draft as it stands), the **dataset version**, the
**environment** whose test connections the cases use, and optionally **several
models** side by side. It can also run a **baseline** - an earlier version - in
the same run, so the two meet the same provider on the same day.

## In the console { #in-the-console }

An agent's **Evals** tab shows a compact pass-rate chart above its run history when measured results are available. The chart stays visible. Each row names the compared versions, status, verdict, model, pass rate and passed/total case count. The chart shows the pass rate run by run,
oldest on the left, a line per dataset, each with its own dash. A point is red
where the run broke cases, green where it fixed them, amber where it did both,
and hollow for a draft; hovering it says what ran, against what and when, and
clicking it opens the run.

Fewer than three measured runs are no trend yet: the chart's place lists them, each
with its pass rate and a link to it, and says how many runs there are so far.

The axis uses times when the history fits within one day, including a past day. Across days it shows dates for older runs and times for today, printing each repeated label once. The tooltip keeps the full start date and time. Past 10 runs a switch above the chart shows
the last 10, the last 30 or every run; it opens on the last 10, and the choice
stays in the page's address, so Back and a link keep it.

The table lists runs newest first, each naming what was tested against
what, its verdict (Breaks 2, Worse overall · 4 broke, First result, Pending) and
each model's pass rate, with the first answers' rate on hover.

**Run evals** opens the start dialog on the obvious answer: the draft against
the live version when the draft differs from it, the live version alone when it
does not, and the draft alone for an agent nobody published. The dataset the
agent was last measured on - or the only one there is - is already chosen; the
environment, recordings and reruns are under **Advanced**. The cost is worked
out as the fields settle and says what grades the answers and what the agent's
and the organization's budgets keep after it; the run starts only from the
button that names the amount. **Draft differs from agent vN** on the agent's page -
vN is the latest published version, and when production's guards hold it on an
older one a second badge says which, such as "production on v1 (waiting for
evals)" - carries a **Test draft** button that opens the same dialog. The publish
dialog says what the draft's last run found - a
[check of the assistant's suggestions](authoring.md#check-with-evals) counts once
they are accepted - or that it was not tested since it last changed, or that the
test it had is out of date, without holding the publish back.

A run's page opens on its verdict in a few sentences - the cases the candidate
breaks or fixes every time it is asked, one quoted with how many tries repeated
it, whether it is better or worse overall when the confirmed changes can tell,
and the pass rate before and after - with what to do next:
see what changed between the two versions (History opens on that comparison,
against the spec the run tested rather than the draft as it is now), show the
cases that broke, go back to Build, or publish the draft.

Publish is the main action only when no regression was confirmed and none of the
candidate's cases was left unanswered or ungraded, and a run of a draft that
changed since offers **Test again** instead. While the run answers it says how
many first answers are in and the comparison waits for both sides. Answers the
judge failed to grade say why and count as neither passed nor failed, and
**Grade again** in the header grades them again without asking the agent, for
whoever may run the dataset and read the run's answers.

Below the verdict are the sides next to each other, how the two compare, and the
cases - each row with a pass or fail dot per side, filtered by outcome or tag,
each opening onto what the case expects and every side's answers, calls and
scorer reasons. Picking a tag reads the sides, the changes and the cases under
it; the verdict stays over every case.

Once its reruns are in, a run sends to the dataset's
[review queue](datasets.md#review) what it can stand behind - each regression
it confirmed and each answer its judge failed to grade, one per case and agent -
and says how many (`routed_to_review`). A
[check of the assistant's proposal](authoring.md#check-with-evals) sends nothing
by itself, since nothing was accepted.

A judge that was skipped sends nothing: its answers wait on the run's page for
**Grade again**. When sending is refused, the
run still completes and its page says why (`routing_error`). **Send failed to review** sends the rest of one
side's failed answers, for whoever may edit the dataset, and a case whose grade
a person overturned is marked as corrected.

Either way an answer takes the place of an older one of its case and agent still
waiting, which leaves the queue undecided - a run says how many as
`routed_replacing` - and an answer older than the one waiting is not sent.
Another agent's answer to the case waits beside it.

A dataset’s **Results → Test runs** view lists every agent measured on it with a shared trend and runs table. **Run evals** opens the start dialog on the dataset, asking which agent to test. Runs whose answers all failed with the same setup error show **Could not run** instead of a pass rate and are excluded from the quality trend.

The dashboard's **Eval runs** card lists the organization's latest runs with
their agent and verdict. An eval's cases and the judge's grading are kept out
of every other dashboard figure. [Activity](https://vstorm-co.github.io/agenticos/console/#activity) lists them
with every other run, labelled **Eval** and **Grader**, and its **Source**
filter narrows to them. Activity's list shows what
every run was asked - its first user turn, or the eval case's question, and for
the judge's run what it graded - so a run can be found again to become a case.
An eval case there opens its eval run on that case, and a case's **See what the
model saw** opens what its model was given.

The card's **See all** opens **Eval runs**, at `/evals`: every eval run you may
see, across agents, newest first, a page at a time. With none yet, it says what
an eval is and where to start one.

## Starting a run { #starting-a-run }

Starting is two calls, so nothing is spent before somebody has seen what it
will cost.

```text
POST /api/v1/agents/{agent_id}/eval-runs/estimate   the estimate, nothing written
POST /api/v1/agents/{agent_id}/eval-runs            the same body; starts the run
```

The body names the dataset (`dataset_id`, `dataset_version`), the candidate
(`candidate: "version"` with an optional `version`, or `candidate: "draft"`),
the `environment_id`, the `model_profile_ids` to compare, and
`paired_baseline`. The estimate is the agent's average cost per run on each
model, over its recent completed runs, times the number of cases, plus a judge
call per case when a judge scores the dataset .

The estimate includes model-backed grading whenever the dataset requires it, priced on the model selected in Grading. No organization switch disables that scorer.

An agent with no history on a model is estimated as typical requests -
`EVAL_FALLBACK_INPUT_TOKENS` in, `EVAL_FALLBACK_OUTPUT_TOKENS` out each - at the
model's own price, or at `EVAL_FALLBACK_CASE_COST_USD` for a model nothing
prices, and the estimate says it is a rough guess (`basis: "fallback"`). An
answer is one request, or `1 + EVAL_FALLBACK_TOOL_ROUNDS` when the agent has a
tool: each tool call is answered in another request.

A judge with no history is
priced as one request that also reads the answer it grades, on the model its
published spec names; the estimate warns when that is the model being tested,
and a run's page when it was. The baseline's cost is part of the total,
unless a recent matching baseline is reused, in which case its first answers
cost nothing and the estimate names the run they come from.

### The budget it leaves { #the-budget-it-leaves }

An eval spends from the agent's and organization's existing monthly budgets.
`total_usd` is the first answers and their grading, and `expected_usd` what the
run most likely costs: that, and half of `rerun_ceiling_usd` for a run compared
with a baseline, because a compared run usually asks about half of the cases it
may ask again. A stability run asks every case again, and a run with nothing to
compare with asks none. The start dialog shows `expected_usd`, with the most the
run may cost beneath it, and a run's page what it spent against both.

The estimate reports the budgets' remaining amounts after the full exposure as
`agent_after_usd` and `org_after_usd`. Starting refuses with `402` when the first pass plus
`rerun_ceiling_usd` exceeds either budget. The ceiling includes every case
flipping, all confirming attempts, the judge and baseline reruns, including a
reused baseline. Actual spending can differ from this estimate. Each model
request still observes the monthly budgets; exhausting one ends the eval as
`budget_exceeded`.

A start may carry the estimate's `at_most_usd` - its first answers, the judge and
every rerun - back as `quoted_usd`, and the estimate's `dataset_version` with it.
Starting then refuses with `409` once the run could cost more than that quote. The
console's start dialog and the Architect always pass both, and the Architect's
approval card shows that price. This compares estimates, not a hard cap on the
provider's eventual bill. Skill update checks, knowledge drafts and a promotion
gate's guards take a `quoted_usd` the same way, and `GET .../gate/estimate` prices
the guards a gate run would start.

The run keeps that price and freezes one answer price per side, including a reused
baseline's possible reruns, plus the grading estimate. In a knowledge check that
searches a draft, the candidate's answer price includes its share of those searches. Under the organization's
claim lock, each admission adds finished spend, the reservations for answers
already under way, and the next answer with grading. An in-flight answer reserves
its side's price or its actual recorded spend, whichever is greater, plus grading.

The judge is linked to its attempt before its first model call. Its recorded cost
raises the grading reservation above the estimate when needed, and remains part
of the run's cost even when scoring fails before a score is saved. If run retention
deletes the judge's cost record, the remaining total is marked partial.

This permits concurrent attempts only while their combined reservations fit.
Before paid grading, the same lock and reservations cover rubric, reference and
case-level judge criteria together. Confirmation reruns must fit as a whole.
A suite uses its ceiling the same way, and a skill-check stage uses what the
preceding stage left of the agent's accepted maximum.

Older quoted runs with unknown per-side prices fail before further paid work and
ask for a new eval with a fresh estimate. Their aggregate estimate is never used
to invent exact side prices. Older runs without a quote retain their behavior.

A run stopped at its price ends `budget_exceeded`, keeps its answers and grades, and names the
accepted price in its error and notification. Already admitted answers and gradings can
cost more than estimated and finish above the quote. This limits admission of
attempts, not each provider request: an agent can make several model/tool requests
within one answer. A hard per-provider-request cap is not implemented here.

A queued knowledge draft retains its quote. Its worker checks the estimate
again before retrieval or model work, and refuses a higher or unknown price.
Existing clients and jobs without a quote retain their previous behavior.

A suite's estimated spend cap also includes confirming reruns and both sides
when paired. Its first publish estimate includes the existing version as the
next publication's baseline even when only one version exists. The run keeps
the cap as its price and is held to it while it runs, as a quoted run is.
A cost-per-pass or latency percentage ceiling is exceeded by any positive
increase from a zero baseline.

### What is refused { #what-is-refused }

A run that could not tell anybody anything is refused before it is estimated:

- a dataset version with no cases;
- scoring with no required scorer applicable to any case: add a check, an expected tool call or grading criteria;
- an agent that was never published, asked for a version - run its draft
  instead;
- a baseline for a first version, which has nothing before it.

A version where only some cases have nothing to grade them still runs, and the
estimate counts them first (`ungraded_cases`): the start dialog, a check of
suggestions and a suite's dialog say "1 case has nothing to grade it. The
result will be inconclusive."

An unknown environment returns 404. Concurrent suite creates or renames with the same name return 409 instead of a server error. A dataset you can view but cannot edit or run returns 403 naming the missing permission; an unreachable dataset stays 404 without permission details. Invalid draft tests explain that the draft cannot be evaluated and keep the field problems beside that message.

### Checking suggestions { #checking-suggestions }

**It learns from training cases only.** Alongside rated chat runs, the assistant reads failed training answers, confirmed regressions, judge reasoning and Review notes from accessible [datasets](datasets.md). It receives training pass rates by tag and judge criterion, plus fixed and broken counts. Holdout questions, answers and grades never enter its prompt. Judge runs and the assistant's own runs remain excluded.

Each case has a fixed train or holdout assignment, preserved across dataset versions. Dataset settings choose the holdout share for future cases only (50% by default); a skill's own test questions are all held out, and their share cannot be lowered. Suggestion checks measure only holdout cases; an improvement session splits the questions again for each of its attempts, by the share the dataset had when the session started, and measures each attempt on its own held-out part. Both require at least five gradable held-out questions.

Copies of training questions or source evidence are excluded using normalized input and source run identity, including hand-entered and generated cases. Below the minimum, a session stops with `no_data`, or refuses the step that would test too few, and says how many questions to add. The run labels both parts and excluded copies. Ordinary suites and promotion gates still count every case.

An improvement session pins its dataset version, its held-out share and chat evidence identities. A later attempt learns from the training results of its own split, so a question one attempt kept aside may help write the next; new chats, new dataset cases and a changed held-out share cannot change what the session measures. Attempts measured on different questions are compared by what each changed against its own baseline, not by their pass rates.

A later attempt learns from the answers the agent itself gave - its draft's, from the last check's baseline - never from an earlier attempt's proposed version, which the draft does not hold. Of each earlier attempt it reads the verdict and only how many held-out questions it fixed and broke, never what the attempt changed: every attempt keeps its own questions aside, drawn afresh, so an earlier change may have been written from questions this attempt is measured on.

The criteria an earlier attempt moved are counted only on this attempt's training questions; where its check graded none of them, the helper is told so rather than shown zeros. At most six recent measured attempts are read.

A human decision and **Undo** invalidate dependent run comparisons and recompute the stored suite results in the same transaction. The run, suite, environment guard and promotion dialog show the corrected verdict and who reviewed it. Audit entries record previous and new statuses and counts; a changed suite verdict sends a new notification. Reviewer names are resolved from current organization membership rather than copied into retained results.

A pass obtained through review permits an explicit promotion. It never promotes or moves a following environment automatically, including during the periodic reconciliation. The environment row shows the actual failed or corrected guard result and links to its check. An earlier result on different questions, grading, thresholds or a different serving baseline stays visible as **Out of date**, with its run link, rather than becoming **Not checked**.

## What each case runs as { #what-each-case-runs-as }

Every case is an ordinary agent run with the surface `eval`. It is checked
against the budgets before each model request and its cost is recorded. It is
kept out of the dashboard's usage figures, which count production alone and
report the eval traffic's cost beside it (`cost.eval_usd`), and run history
leaves it out when asked to (`?exclude_surface=eval`). Its single-run read
names the eval run and case it answered (`eval_case`), for a reader who may see
the dataset. It runs as the person who started the eval, with their current role,
and does not read or write their personal memory.

That role is read again before each case. When the starter has left the
organization, lost access to the agent or the dataset, or had their key revoked,
the run fails before it answers another case.

An agent with a [completion check](https://vstorm-co.github.io/agenticos/reference/capabilities/#completion-check) is
checked in its evals too, so a case's run carries the same review rounds and may
be recorded as partial.

Each case runs **isolated**, as [Environments](https://vstorm-co.github.io/agenticos/environments/#in-an-eval)
describes: a tool with a test connection on the run's environment runs against
it, a read of this deployment's own data runs on the normal connection, and
anything that writes, or reads from outside the deployment, is not executed -
the call and its arguments are kept as an intended call, which the trajectory
scorer still judges.

That includes the web. **An eval of an agent that fetches pages, searches the web
or delegates to another system's agent does not do any of it live**: the model
is told the tool is not available in an isolated run and answers without it. A
case answered from its recording, below, still gets what the original run
fetched. The judge is unaffected: it reads only the knowledge bases, context
files and skills the platform hands it, all of which stay inside.

Every isolated attempt uses a disposable workspace scoped to its own run, even
when the agent normally shares files by conversation, user or agent. It needs
no chat conversation and cannot reuse those persistent files. The workspace is
released when the run finishes.

A case taken from a conversation can be answered **from the recording** of the
run it came from (`from_recordings`): a call that matches the recording gets the
recorded result, and one that does not is held and marked divergent. A case
without a usable recording runs isolated without one. A code-mode agent's
script runs again, and each call it makes is answered from the recording; the
case lists those calls under the script.

### A draft is never counted as a version { #a-draft-is-never-counted-as-a-version }

A draft runs through the same path, with two differences. It is validated
against the starter's own access first - everything a publish would check -
because a draft was never validated when it was saved. And its runs are
attributed to no version: they do not appear in a version's usage, and a
version's numbers never include answers its draft gave.

The draft is copied when the run starts, so every case answers the same
content even if somebody keeps editing.

## Running and cancelling { #running-and-cancelling }

A run is executed in the background, as a job of its own in the worker, so it
survives the API restarting. Cases run a few at a time: at most
`EVAL_RUN_CONCURRENCY` per run, and at most `EVAL_ORG_CONCURRENCY` across all of
an organization's eval runs, so a 500-case dataset cannot take every request a
provider allows the organization.

Cancelling (`POST /api/v1/eval-runs/{id}/cancel`, by whoever started it or
anyone who may edit the agent) stops what has not started: cases already running
finish and are kept, and no other case starts. Cancelling a run's job in
**Admin** → **System** → **Background jobs** before a worker took it cancels the run the
same way, within seconds.

A run its worker cannot finish - the database lost mid-run, say - ends `failed`
at once, as an agent run does: its running cases fail, the rest are skipped, and
its page says it stopped on an error and should be run again. It is not resumed.
A run whose job ran out of time, or whose worker shut down under it, ends
`failed` at once the same way.

A worker can also die without a word. A running run's worker says it is alive
every `EVAL_HEARTBEAT_SECONDS`; one that has not, and whose cases have not
moved, for `EVAL_ABANDONED_AFTER_MINUTES` is failed by a sweep the worker runs
every minute, which also frees its slots. A worker whose heartbeats fail that
long - on a host too loaded to reach its database - is failed the same way while
it still works, and its run has to be started again.

A queued run has no worker to say it is alive yet. It may wait for a free
worker, or behind a paused kind of job, for as long as its job is queued; the
sweep fails it once no job is left to run it. A case a dead worker left running
under a run that has already ended is failed after the same
`EVAL_ABANDONED_AFTER_MINUTES`. A running case counts against
`EVAL_ORG_CONCURRENCY` until it ends, also after its run was cancelled.

While a run is queued or running, the environment it names and the model profile
any of its sides runs on cannot be removed: its remaining cases would answer
against production's connections, or on another model than the cases before
them.

## Results { #results }

The result leads with the outcome and the answers to review. A comparison shows the number of passing answers before and after. Open a question to read its response and grading. **How this was tested** keeps criterion-family results, cost and run mechanics on demand; opening those details keeps the answers visible. The outcome filter and selected question remain in the URL.

Every attempt keeps the answer, the calls it made - each marked executed,
blocked, replayed or divergent - every scorer's verdict and reason, its cost,
its tokens and its latency. The answer and calls are copied onto the result,
because a case run has no conversation to keep a transcript in.

Each arm of the run is summarised on two axes, and per tag:

| Axis | Measures |
|---|---|
| Quality | Pass rate over the decided cases, each as most of its tries came out; the first answers' rate beside it; how many were left undecided, and why; **Criteria passed** (`partial_credit`), the mean share of each case's criteria its first answer passed - six of seven counts 6/7 where the pass rate counts the case failed - with `criteria_passed` and `criteria_graded` |
| Efficiency | Cost per passed case, tokens per case, and latency at p50 and p95 |

Every attempt comes out one of four ways (`state` on the attempt):

- **passed** or **failed** on its grade;
- **failed** too when the agent's run failed - a tool that raised, its step
  limit, a loop, a guardrail, a request the provider refused - which fails a
  suite outright, even when the case's reruns pass;
- **incomplete** when the provider failed after its retries (an error 5xx, 408
  or 429, or no answer at all), a scorer raised, the run was cancelled, ran
  out of budget or reached the price it was started at, or its tries tied;
- **ungraded** when no required scorer applies to the answer.

Neither of the last two is ever a pass; the summary counts them apart
(`incomplete`, `ungraded`).

A run's header says "Pass rate 67% · 1 of 3 cases undecided" and calls the
result inconclusive until every case is decided. A provider that rejects the
credentials is named as such, and a side whose every answer failed with one
error says so instead of a verdict. A case the agent crashed on where the
baseline passed is a regression like any other, shown with its error.

An answer the judge failed on or skipped is **not graded**: the run lists those scores as
`ungraded_score_ids`, and grading them again
(`POST /api/v1/datasets/{id}/scores/rescore`) reads the answer kept on the
attempt rather than asking the agent. A person's verdict in the
[review queue](datasets.md#review) replaces the scorers' outcome for that case,
and the run's numbers follow it, as they follow a new grade.

A judge that searches - [Knowledge search](concepts.md#system-agent-spec) on
its Toolbox tab - checks an answer's facts against the knowledge bases of the agent
that gave it, and each of its grades lists what it found there, the document and
the start of the passage, under its reason. Until its runs give it a history,
the estimate prices each grading at the judge's steps. A judge starts at
temperature 0, so the same answer is graded the same way twice, and its page
warns when that is raised.

A passage it found is shown only to a reader who may see the answer and read
the knowledge base it came from, and credentials in it are redacted before it is
kept. A passage that does not name its knowledge base is shown to nobody, since
it may have come from somebody's personal knowledge base.

A finished run keeps its first candidate's verdict, counts and pass rates as
`outcome`, so a listing reads them without comparing every run again. It is
compared again when a person has decided one of the scores it rests on since,
or one was graded again.

```text
GET /api/v1/agents/{agent_id}/eval-runs      an agent's runs, newest first; ?draft=current
GET /api/v1/datasets/{dataset_id}/eval-runs  a dataset's runs over the agents the reader may see
GET /api/v1/eval-runs/{id}                   one run, with each arm's summary and its outcome
GET /api/v1/eval-runs/{id}/cases             cases, what each expects, and every attempt;
                                             ?outcome=, ?tag=, ?arm_id=, ?case_id=
GET /api/v1/eval-runs/{id}/comparison        a candidate arm against its baseline
GET /api/v1/eval-runs/{id}/arms/{arm}/spec   the spec one side ran; needs agents:edit
```

`?draft=current` keeps the runs that tested the draft as it stands now - the
same spec, whatever order its keys were stored in, a check of suggestions since
accepted among them - which is what the publish dialog reads. `?draft=earlier`
keeps the runs that tested another draft since the latest version was published -
a check only once one of its suggestions was accepted: the test the draft has
moved away from. A check measured against the draft itself counts in neither.

A judge criterion can apply to every case or only cases carrying any of its selected tags. In **Grading**, choose the tags and check the coverage count; a case with several matching tags is counted once. Unmatched criteria are omitted entirely, so they cannot fail or leave that case undecided. Review notes can become criteria for a selected case tag. Changing a scope changes the scoring fingerprint; guarded suites adopt it only after an authorized pin move.

## Comparing with a baseline { #comparing-with-a-baseline }

`criterion_change` is the net number of confirmed criterion fixes, divided by every paired criterion grade. It is computed before limiting the response detail. When whole questions do not change and several attempts improve criteria alone, Improve prefers the larger normalized criterion change; exact ties retain the earlier attempt. Invalid comparisons do not aggregate or return criterion movement. Incomparable baselines do not trigger paid confirmation reruns.

Criterion names, per-criterion grades and skill attributions require `runs:view`, access to the session's pinned dataset and access to every named skill. Skill-check details require all contributing datasets. Hidden or missing sources hide these details without changing stored results. Result notifications check the recipient's current access before including criterion details. Stored criterion-bearing notifications recheck those sources whenever the inbox is read and before delayed delivery; missing provenance or revoked access hides the notification.

Stored skill sources use stable IDs: renaming a skill preserves its identity, while deleting it and reusing its name never restores access to old evidence. Session criterion details with a named skill but no original skill ID are hidden as well. The optional displayed skill name never grants access: the original ID is still checked when its label is absent.

Interactive comparison reads allow up to 30 requests per person and 60 per organization per minute, with one comparison executing per organization at a time. Console and API requests share these limits. Excess or overlapping requests return HTTP 429 with `Retry-After`; clients should wait before retrying. Shared Redis coordinates workers, with a local per-worker floor during an outage. Manual verdict updates for eval-backed scores use the same budget and claim, after dataset authorization and before changing the score or cached results.

Reading a run compares it again only when a person decided one of its scores since its verdict was kept, and that comparison takes the same claim and budget. While the claim is taken, a list of runs and the Builder's note on whether a change of model may be accepted show each run's verdict as it was kept, and reading the run on its own returns 429. Accepting the change still compares. A check on an eval suite keeps the suite's verdict with the run's own, so reading it again compares nothing.

Readers need `runs:view` before claiming concurrency or spending quota. Active comparisons renew their claims; the 120-second expiry recovers crashed holders. A failed Redis renewal logs the failure and retains the per-worker floor.

Busy refusals do not consume the per-minute read quotas. The console pauses polling until `Retry-After` expires.

A comparison matches the two sides case by case on the case's stable id, and
reports each case as a **regression** (passed, now fails), **fixed** (failed,
now passes), unchanged, or incomplete. Cases only one side answered are counted
as not compared. So is a case whose input, history, reference answer,
counter-example, expected calls or checks changed between the two sides
(`changed`): tightening a check is a change of the case, not of the agent, and
the run's page says how many changed since the baseline. A change of its tags
or note does not count.

The baseline is chosen **when the run starts**, kept on the run as a side of its
own, and never chosen again: opening the run after the next publish shows the
same comparison.

**The default baseline is cheap**: the last completed run of the same dataset
on the version before the candidate - the published version, for a draft. Only
a run of that version as published counts: on its own model, with no proposed
skill or context body, every case answered, graded with the same scoring and
run in the same environment with the same `from_recordings` and `live_reads`.
When there is none, the run has no baseline; the estimate says so
(`missing_baseline_version`), and the start dialog offers to run that version
beside it instead. Both sides are labelled with their date, model and dataset
version, because the two may differ in either of the last two.

A run may instead name an **earlier run** of the same agent and dataset as its
baseline (`baseline_run_id`), one that completed - which is how an
[eval suite](#suites) checking the same version every day sees it drift.

### A baseline in the same run { #a-baseline-in-the-same-run }

When a decision rests on the result - a promotion gate, a proposed change
checked with evals, a model comparison - the baseline runs **in the same run**
(`paired_baseline`, and always for `purpose: "gate"`). Providers drift between
days, and a regression measured against last week's answers may be the
provider's, not the agent's.

A completed baseline arm stands in for running one only when its version,
dataset version, model, scoring and judge all match, it ran in the same
environment with the same `from_recordings` and `live_reads`, and it finished within
`EVAL_BASELINE_CACHE_HOURS`. No context file the agent binds may have changed
since that run: a context file is read live at every answer. The run says which
run it reused. Only its first answers are reused: a case that flips is asked of
it again in this run.

A baseline that is the agent's draft - what an Improve session measures each
attempt against - is matched by the draft's exact fingerprint, and only when the
earlier run left out exactly the same cases. That run may be the session's previous
check, or a run of a published version whose spec the draft still is, so a session
started from an unedited draft reuses that version's own eval.

A session leaves out its own evidence in every check, so while the draft is
unchanged the baseline answers at most once per session. A run that asked more
cases is never cut down, because a reused arm's answers are read whole. A reused
baseline costs nothing in the estimate. A published baseline with cases left out
is never reused.

### A flip is confirmed before it counts { #a-flip-is-confirmed-before-it-counts }

A case that flipped is rerun `EVAL_RERUNS` times (2 by default) when the first
answers are in. A regression is **confirmed** when every rerun of the candidate
fails again and, for a baseline in the same run, every rerun of the baseline
passes again; otherwise it is reported as **unconfirmed**. A fix is confirmed
the same way.

Every baseline is rerun beside the candidate - one that answered
here, or one whose first answers came from an earlier run - so both sides
confirm a flip the same day, and one lucky answer of the baseline confirms
nothing. The one exception is a baseline that is the candidate itself at an
earlier time - the same spec on the same model, run the same way, as a suite
checking one version every day compares with: its reruns would only be the
candidate's again, so it is not rerun, and the candidate's reruns alone
confirm the drift.

A case passes only when every criterion it is graded on passes - each check,
judge criterion, expected tool call and reference grade - so a change that
fixes one of a case's several failing criteria flips no case. The
comparison's `criteria` lists, per criterion, how many cases both sides
graded on it, how many each side passed on its first answer, and the fixes
and breaks every rerun on both sides repeated. It lists at most 200: past
that, every criterion that moved comes first, then the ones failing most
often.

Criteria are also counted by **family**: the checks and judge criteria that
test one thing across the dataset, named by a check's
[`family`](datasets.md#checks). A criterion whose check names none is a family
of its own. A family passes in a case when every criterion of it does there, and
the comparison's `families` lists, per family, the cases both sides graded,
how many each side passed, and the cases it flipped on. It lists at most 200
families: past that, every family worse or better comes first, then any other
that moved, then the ones failing most often.

A family is **settled**
when its own flipped cases are enough for an exact McNemar test to tell which
way it moved; then every flip counts. A family that moved on two cases or more
without being settled has those cases rerun, and only the flips every rerun
repeated count. A family that moved on one case decides nothing and sends
nothing to be asked again. Beside the cases whose outcome flipped, these are the
only cases rerun.

A run that keeps questions aside for an Improve session is judged on them
alone, so only its held-out cases are rerun, and its families settle on those
cases. Its training cases are never asked again: the next attempt reads their
first answers, and nothing reads a rerun of them. Its rerun ceiling counts the
held-out cases alone.

The verdict below stays about whole cases; an
[Improve session](authoring.md#the-improve-wizard) and a
[skill check](skills.md#the-rule) read the families when no case flipped.

A run compared with a baseline needs at least one rerun; a run with
none may skip them. A run compared with an earlier run it never asked again -
one written before baselines were kept on runs, or one compared by hand with
another run - says so, and none of its flips is confirmed.

Reruns raise the bar rather than lower it: a flip confirms only when it holds on
every rerun, so more reruns confirm fewer flips. A small or cheap model that
answers a case differently from one try to the next leaves its flips
unconfirmed, and the verdict reads `no_difference` even when the pass rate
moved - that means the model is unsteady on those cases, not that nothing
changed. What helps is more cases in the dataset, a steadier model or a lower
`temperature` in its [model settings](https://vstorm-co.github.io/agenticos/models/#model-settings), and reading the
unconfirmed cases in the table.

A run's page says so when nothing held but three or more cases changed once, or
the two pass rates are 20 points apart or more.

The grading can move as much as the model. A judge whose criterion sits on its
threshold - a 1 to 5 scale passing at 4, say - grades nearly the same answer
both ways, so the same version scores differently on the same cases. An
[Improve session](authoring.md#the-improve-wizard) reads this from its own
checks, with no new model call, and its Result says so when answers were graded
both ways on re-asking within an attempt, or today's version moved between
attempts on the held-out questions they shared - fewer than five shared are too
few to judge.

Use clear yes/no criteria, deterministic checks for format and length, and enough representative cases. Choose an appropriate independent grading model explicitly in the dataset’s **Grading** tab; model price does not establish grading quality.

### How steady the answers are { #how-steady-the-answers-are }

A **stability run** measures the noise before anything is compared. It asks
every case of the dataset, then asks each one again - `reruns` times, once by
default - and compares nothing. The run counts the cases graded passing one time
and failing another: as many as two of them, or a fifth of the cases asked, mean
a comparison on this dataset would most likely show nothing, because the answers
or their grading move on their own. Only a case with a graded first answer and a
graded re-ask counts.

Before an [Improve session](authoring.md#the-improve-wizard) starts, the test of
how the agent answers today is a stability run of the draft, asking each
question twice: by default for a dataset of fewer than 40 questions, and on
request for a larger one, since it doubles the cost. When it finds the answers
unsteady, the start screen says the session will most likely show nothing, with
a link to the grading criteria and to the Grading model. The latest such run of
the draft is shown again after the page is reloaded.

Through the API it is `stability: true` on a run of the draft or a version,
without `paired_baseline` or `baseline_run_id`; its read has `purpose` `stability`
and `stability` with `asked`, `unstable` and `noisy`.

### What the verdict says { #what-the-verdict-says }

The verdict rests on the confirmed flips only. One confirmed regression makes
the candidate `worse` - a case it breaks every time is reason enough not to
publish - confirmed fixes alone make it `better`, both make it `mixed`, and no
confirmed flip at all is `no_difference`. Each flip names the case's question.

Separately, an exact McNemar test over the confirmed flips gives `overall`:
`worse` or `better` when it tells the two sides apart at `EVAL_SIGNIFICANCE`,
and null when the flips are too few, as they are on most small datasets.

The pass rate counts each case by the majority of its decided tries - its first
answer alone when it was not rerun, and a person's verdict on that answer over
both - so it agrees with the confirmed flips. The first answers' own rate is
kept beside it as `first_pass_rate`.

### A different judge invalidates the comparison { #a-different-judge-invalidates-the-comparison }

Every score records the [judge that graded it](datasets.md#judge): its model,
its version, a fingerprint of the rubric and the version of the judge's own
prompt. When the two sides were scored with different scoring settings, or
graded by a different judge, model, rubric or prompt, the comparison is
`invalid` and gives no verdict - a flip there says something about the grading,
not about the agent. A baseline graded under an earlier judge prompt says so,
and is not reused as a cached baseline.

A run whose judge changed while its cases were graded is `invalid` too: a case
whose tries carry two judges' grades settles by whichever graded more of them.

### Two axes, quality first { #two-axes-quality-first }

The verdict is about quality. Efficiency is reported beside it, never folded
in: cost per passed case, tokens and latency are each `better`, `worse` or
`unchanged`, where a change within `EVAL_EFFICIENCY_TOLERANCE` is unchanged.

## Comparing models { #comparing-models }

Naming several `model_profile_ids` runs the candidate once per model in the
same run, each as an arm of its own. Each arm reports its pass rate, cost and
latency side by side. With a baseline in the same run, the baseline runs on the
first model named, and every arm is compared with it.

## Suites { #suites }

A **suite** is an eval run nobody has to remember to start. It names the
agent, the dataset, the environment whose version it checks and a threshold
every result must meet, and it runs on its own. The **Suites** card sits under
the runs on an agent's Evals tab: each suite's dataset, when it runs, its
threshold and how it last came out. Opening one lists every result, why it fell
short, the cases that broke and a link to the eval run behind it; that run's
page names the suite that started it.

The suite list and detail return `owner_email` only to readers with
`members:view`. Other readers can still see the suites they have access to,
with `null` in that field.

### When a suite runs { #when-a-suite-runs }

Any combination of:

- **On a schedule** - a cron expression read on the wall clock of a time zone,
  so `0 6 * * *` in `Europe/Warsaw` is six in Warsaw either side of a clock
  change. It checks the version its environment serves - the production version
  checked daily catches a provider's model drifting and a knowledge base
  changing underneath it. A fire missed while the worker was down runs once.
- **On publish** - every new version, with the version before it run beside it
  in the same eval run.
- **On promotion** - a version promoted onto the suite's environment (the
  default one when it names none), measured against the version it replaced.
- **When a dependency changes** - a skill or a context file the checked version
  binds is edited, or a document in a knowledge base it searches is added,
  reingested or deleted. Specialists the version defines count as the version. A burst of
  changes is one run, due `EVAL_SUITE_DEPENDENCY_DEBOUNCE_SECONDS` after the
  first. A model profile cannot change in place - pointing an agent at another
  one is a publish - and a provider changing the model behind it is what the
  schedule catches.
- **Run now** - by hand, as whoever presses it.

A scheduled run checks something new only when the version or what it reads
changed since the suite last ran. So each suite records when that last
happened - a publish or a promotion that moves the version it checks, or a
change to a dependency that version reads, whether the suite runs on that
change or not - and each scheduled result records whether it followed such a
change. Housekeeping suggests **Run on change only** for a suite whose
scheduled runs mostly followed none; see
[Housekeeping](https://vstorm-co.github.io/agenticos/governance/#housekeeping). The suite's results show how many
of its scheduled runs in 30 days followed a change.

A suite waiting to check a version absorbs the next trigger for the same
version, so a publish followed by the promotion of that version is one run. A
suite runs one eval run at a time; a change that arrives while it runs waits
for the next one. A paused suite does not run, by any trigger or by hand. Archiving its agent pauses a suite too, and restoring the agent leaves it paused for somebody to resume (see [Archiving an agent](concepts.md#archiving-an-agent)).

A suite that **guards an environment** also runs before a promotion onto it -
on the version about to be promoted, beside the one the environment serves -
and the promotion waits for it to pass; see
[Guarding a promotion with evals](https://vstorm-co.github.io/agenticos/environments/#guarding-a-promotion-with-evals).
Its results read *Before promotion* (`gate`). A suite that guards an
environment is pinned to the dataset version and the scoring it had when it
became a guard, so editing the dataset does not change what it checks until the
pin is moved. It cannot be deleted until it is taken off there.

### What a result must meet { #what-a-result-must-meet }

Without a minimum pass rate or an earlier comparable result, a complete first measurement reads **Baseline set**, even when every case failed. It is a reference for later comparisons, not a pass: it does not open a promotion gate or move a following environment. Set a minimum if the suite must enforce an absolute quality floor. Existing passes granted without either bar are reclassified on upgrade; environments already promoted are left for an operator to assess.

A result **fails** when more cases break reproducibly against the baseline
than the suite allows - none by default, so one confirmed regression fails it -
or when the settled pass rate, each case counted by the majority of its
attempts, falls below the suite's minimum. The McNemar direction is shown
beside the result and never decides it. Two optional ceilings check
efficiency: the rise in cost per passed case and in p95 latency against the
baseline; left empty, they check nothing.

A result whose comparison is [invalid](#a-different-judge-invalidates-the-comparison),
or with any case left incomplete or ungraded, is **inconclusive** - never
passed - unless something failed outright: a confirmed regression, or a
minimum the pass rate misses even were every undecided case to pass. It names
the cases left undecided.

A guardrail block is graded as a refusal, including its recorded reason; content withheld by an output guardrail is not scored. Waiting for approval or a person's answer, cancellation and an unfinished run leave a case incomplete. A failed run, a stopped loop or a step limit counts as a crash. The crash count records first answers independently of the settled majority: any such crash fails a suite even if reruns pass or tie.

An isolated case never waits for a person: an approval or a question that reaches the end of a step, in the agent or in any delegate, is settled inside the run: the approval is refused in the words the isolation guard uses, the question is told that nobody can answer it, and the answer is graded with that in it.

A guard holds its judge publication as well as its dataset and scoring. Republishing the judge does not change guard runs or their rescoring. Moving that pin needs `promotions:override` and records the old and new judge versions in `agent.environment_guards_changed`. A missing pinned judge leaves grading incomplete; it never falls back to a new publication. After upgrade, old runs without a recorded judge pin cannot open a guard.

For an unguarded suite, republishing the judge changes how answers are graded, so its next comparison is inconclusive once and its owner is told. A pass
rate below the minimum fails a result whatever its comparison: the minimum
needs no baseline. A result whose eval run was cancelled is inconclusive too,
and says so; one whose run failed is an error.

A suite does not run when its estimate exceeds the remaining budget or its own ceiling, when it has no published version to check, or when no required scorer can decide a case.

Scheduled and dependency runs are compared with
the suite's last passing run of the same version - the last state known to be
good, so a case that broke stays broken until it is fixed - and so measure
drift; a publish or a promotion runs its baseline in the same run. After a
result that could not be compared with that run - the grading changed since -
the next one runs the version before beside it, graded the way it is now, so it
can pass again and become the run the ones after it are compared with.

When running both would cross the suite's `max_run_usd` and the candidate alone would
not, the candidate runs without the version before beside it: against the last
comparable run of that version if one is left, else held to its own numbers.
When nothing compares, the result says "Not compared: running the earlier
version too would exceed the suite's cost cap.", and a pass that says so tells
its owner.

A [check of the authoring assistant's suggestions](authoring.md#check-with-evals)
run on a suite is held to the same threshold, but it is not a result of the
suite: it is in none of its history and notifies nobody.

### Who it runs as, and who is told { #who-it-runs-as-and-who-is-told }

A suite runs as whoever last saved it - its **owner** - with that person's
authority as it is when the run starts. Nobody watches a scheduled run start,
so saving a suite is agreeing to its spend, and the form prices one run and a
month of the schedule first. Somebody else who changes the suite takes it
over. A suite whose owner leaves the organization, or can no longer run it,
pauses with the reason and says so - as does one whose environment is removed,
paused already or not, rather than quietly checking another version. It resumes
once somebody chooses an environment for it again.

The owner is told when a result fails, is inconclusive or does not run - once
per run of such results on a version, naming the cases that broke or went
ungraded - in the notification
center and by email where they have it on. Slack is not a notification
channel yet.

## Settings { #settings }

| Setting | Default | What it decides |
|---|---|---|
| `EVAL_RUN_CONCURRENCY` | `3` | Cases one run executes at once |
| `EVAL_ORG_CONCURRENCY` | `6` | Cases one organization executes at once, across its runs |
| `EVAL_RERUNS` | `2` | Reruns of a flipped case; a run can ask for 0 to 5 |
| `EVAL_BASELINE_CACHE_HOURS` | `24` | How old a matching baseline may be and still be reused |
| `EVAL_SIGNIFICANCE` | `0.05` | The level below which confirmed flips are a verdict |
| `EVAL_EFFICIENCY_TOLERANCE` | `0.05` | A relative change in cost, tokens or latency counted as none |
| `EVAL_FALLBACK_INPUT_TOKENS` | `2000` | The input tokens a request is priced at on a model with no history |
| `EVAL_FALLBACK_OUTPUT_TOKENS` | `400` | The output tokens a request is priced at on a model with no history |
| `EVAL_FALLBACK_TOOL_ROUNDS` | `2` | The requests an answer from an agent with tools takes beyond one, on a model with no history |
| `EVAL_FALLBACK_CASE_COST_USD` | `0.05` | The estimate per case on a model with no history and no known price |
| `EVAL_ESTIMATE_SAMPLE` | `50` | How many recent runs the estimate averages |
| `EVAL_ABANDONED_AFTER_MINUTES` | `10` | How long a running run may stand still, its worker silent, before the sweep fails it |
| `EVAL_HEARTBEAT_SECONDS` | `60` | How often a working run says it is alive |
| `EVAL_SUITE_DEPENDENCY_DEBOUNCE_SECONDS` | `600` | How long a suite waits after a skill, context file or knowledge base changed, so a burst of changes is one run |

## Access { #access }

Starting a run - or asking what it would cost - needs `runs:view` first: a run
is paid for, and whoever could not read it or cancel it may not start it,
whatever grants they hold. Where the console would otherwise offer them a start
control, it shows it disabled, saying why. Every way to start one asks the same: Run evals, a suite, Test draft
and the assistant's Check with evals.

A start then needs `datasets:run` on the dataset and `agents:run` on the
agent, each resolved with the resource's grants. Running the draft also needs
`agents:edit` on the agent, because the draft is the editors' work in progress.
The judge, when one scores the dataset, needs what
[scoring](datasets.md#scoring) says.

Reading a run needs `runs:view`, and that the reader can see both the agent and
the dataset - a run over a dataset the reader cannot open is not listed, and
asking for it by id answers `404`, as a run of another organization does. A
dataset's runs also need `datasets:view` on it, and list only the agents the
reader may see.

Deciding on one of a run's answers, or grading it again, needs `runs:view` and
the agent that answered as well as the dataset's own permission - `datasets:edit`
to decide, `datasets:run` to grade. Either changes the run's verdict and what was
built on it: a suite's gate, an improvement session, a skill check. A grant on the
dataset alone does not open them.

Setting up, changing, pausing or running a suite needs `agents:edit` and
`agents:run` on the agent, `datasets:run` on the dataset and `runs:view`, and a
person signed in as
themselves: a suite spends as whoever saves it, so neither an API key nor an
administrator acting as somebody can. Reading an agent's suites needs
`runs:view` and the agent; the questions of the cases a result names are shown
only to a reader who may open the dataset.

## What a run keeps { #what-a-run-keeps }

A result holds the agent's answer and the arguments of every call it made, so
it can hold personal data from the case it answered and from the recording it
was answered from. It is deleted with its run, and a run with its agent or its
dataset; deleting the conversation a case was taken from does not delete
results already produced from it. [Data protection](https://vstorm-co.github.io/agenticos/data-protection/)
lists it with the other stores.

Recognized secrets in retained answers, tool-call evidence and errors are replaced with the same placeholders used in Review and dataset cases. Initial scoring evaluates the original answer in memory before persistence; rescoring uses the retained, redacted evidence. The upgrade also redacts existing results and cannot restore removed secrets on downgrade.
