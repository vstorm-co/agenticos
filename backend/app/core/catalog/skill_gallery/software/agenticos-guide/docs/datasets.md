---
title: "Datasets"
description: "Datasets hold the questions an agent is tested on, as versioned cases written by hand, imported from CSV or JSONL, or taken from a rated answer."
---

# Datasets

A **dataset** holds the questions an agent is tested on. Without one, every
check of "did this change make the agent better" is somebody trying a few
prompts by hand and remembering how the last answer looked.

Each question is a **case**: the message the agent answers, and what a good
answer looks like. Cases come from four places - written in the console,
imported from a file, taken from a real conversation where somebody rated
the answer down, or drafted by the case generator and accepted by a person. The last is usually the most useful, because it is a question
a person actually asked and an answer that actually disappointed them.

A dataset opens on its cases, under one header that says how many questions the agent last answered well. When something needs you, it comes first: answers waiting for a review stand over the list of datasets with a **Start** button.

**Test runs**, **Review answers**, **Key coverage**, **Settings** and earlier versions are in the dataset's **⋯** menu, together with **Import** and **Add from Activity**; **Back to cases** returns. While a run answers, the page shows a square per question that fills in as it is graded, dark when it failed.

On a wide screen the questions are a list and the chosen one is open beside it: what somebody writes, the answer to expect, and what the agent last said, with **Edit** and **Ask it again**. Asking again runs that one question and leaves the dataset's standing as it was. A mark before a question shows how the last finished run answered it.

Once two versions of an agent have been measured, **By version** shows every question against every version, with the share of right answers under each column. Click a column's heading to open that eval run.

**Generate cases** opens its configuration dialog directly from Cases. Starting generation opens the proposals view; cancelling keeps you with the cases. Reference and actual answers support Markdown, with expandable previews for long content. On a wide screen, answer details show them side by side.

Choose the grader's model and instructions in **Settings**, along with generation and improvement configuration. Saved models use a compact searchable selector; **Add model** opens the provider, model and key form. Instructions use the Markdown editor. Helpers are code-defined; no helper agent needs to be created or published. A queued task keeps the configuration it started with.

For generation and improvement, a dataset adds its own guidance below the platform's rules for that helper. The rules - held-out questions are not learning material, run text is data, no personal details in a case - always apply, and the guidance cannot change or remove them. The editor holds only the guidance; the rules are shown read-only beside it.

## From a new dataset to results { #dataset-workflow }

Use Cases to prepare data, Test runs and Review answers to inspect results, and Settings to configure grading and helpers.

1. **Add cases.** Start with a written question, import a CSV or JSONL file, or generate proposals to review. You can also copy an answer from Activity.
2. **Set grading.** Choose the checks, reference comparison or judge criteria. Settings flags cases that have nothing to grade them.
3. **Test an agent.** Open **Test runs**, choose an agent and check the estimated cost before starting. Once grading is configured, a button at the bottom of grading in Settings takes you here.
4. **Review results.** Inspect the answers and the criteria they passed or failed. Completed evals offer a shortcut to Review.

Click a question to open it; its action menu holds Edit and Delete.

## What a case holds

| Field | What it is |
|---|---|
| Input | The message the agent answers |
| Conversation before the input | Optional earlier turns, oldest first. With them, the case is a conversation prefix and the agent answers its last turn |
| Reference answer | What a good answer says |
| Counter-example | An answer known to be wrong |
| Expected tool calls | The tools the agent should call, each with the arguments that must match. Arguments a case does not list are ignored. A case also says how the calls are matched: `any` order, `in_order` with other calls allowed between them, or `exact` - these calls, in this order, and no others |
| Checks | Rules about the answer, each an object whose `type` names the rule, with that rule's parameters beside it. [Grading](#checks) lists the types, and a case with a type it does not know is refused |
| Tags | Labels for grouping results, such as `billing` or `refusal` |
| Note | Why the case exists - what went wrong, or what it guards |
| Source | `manual`, `import`, `conversation` or `synthetic` - set by the platform, not typed |

A case has to say what its answer is tested against: a reference answer, a
counter-example, an expected tool call or a check - at least one of the four. A
case with only an input could never fail, so it is refused: the form will not
save it, the API answers 422 naming `reference_answer`, and an import names the
row.

A good case is small: one question, and the one thing a right answer has to get
right. A reference answer or a counter-example is usually enough. Add expected
tool calls when the agent has to act rather than answer, checks when a rule can
be stated exactly, and the conversation before the input only when the question
depends on it. The note is for the next reader: what went wrong, or what the
case guards. Creating your first dataset in the console offers a guided walk
that ends on writing its first case field by field.

A case taken from a conversation also keeps a link to the run, the conversation
and the message it came from. The question and the answer are copied into the
case, so the case stays complete after the run itself is removed by retention.

Attachments are not part of a case in this version. A case is text.

## Every change is a new version { #versions }

Adding, editing or removing a case, importing a file, and accepting generated
cases each create a new **version** of the dataset, numbered from 1. A version never changes after it is
created. An edited case is stored as a new revision, and the version before the
edit still holds the old one.

This matters when you compare results. Two eval runs over the same version saw
the same questions, so a difference in their results comes from the agent, not
from the test. The dataset page shows the newest version by default; choose an
older one from the version list to read it. An older version is read-only.

Renaming a dataset or changing its description, with **Edit details** on its
page, does not create a version, because neither changes a case.

The version list shows the newest hundred versions; an older one is opened by
typing its number. A version stores only what it changed: an
added or edited case is a new case revision, and a removed one stores nothing,
so a long history costs what changed rather than every case on every version.
One organization's datasets store at most `DATASET_MAX_VERSION_ROWS_PER_ORG`
case revisions together (5 million by default, see
[Configuration](https://vstorm-co.github.io/agenticos/configuration/#datasets)). An add or an edit past that is
refused with how many are stored; removing a case is always allowed, and
deleting a dataset frees its revisions.

### Unsaved changes { #unsaved-changes }

Because every save is a new version, nothing is saved for you while you edit.
A case you are writing, a change to **Grading**, the dataset's details and the
choices in **Generate cases** stay on screen until you save them. If you try to
leave first - with a link, Back, closing the editor, another tab or version of
the dataset, another organization, or signing out - the console asks whether to
**Save**, **Discard** or **Stay**. Save is offered only where the change can be
saved from there as it stands. Closing or reloading the browser tab shows the
browser's own warning instead.

An unsaved case or Grading change is also kept in your browser, never on the
server. When you come back to the dataset, it offers to restore the change. If
the dataset has a newer version by then, it says so and offers only to discard
the change, with a way to see what it was so you can make it again. The copy is
removed when you save or discard, when you switch organization and when you
sign out. A very large change is not kept.

## Adding cases

### In the console

Open **Datasets**, create a dataset - it opens as soon as it exists - and choose
**Add case**. Write what somebody asks and what the agent should answer; **Uses a tool**, **Must not say**, **Earlier messages**, **Other checks** and **Tags and note** open only when you need them.
Earlier messages are written turn by turn, each expected tool call as a tool name
and its arguments as name and value rows, and each check as a type picked from
the list beside what it checks. **Edit as JSON** shows the whole case in the shape
an import holds.

**From real conversations** lists your newest chats beside the form. Pick one, choose the message worth testing, then keep the agent's answer or correct it.

A question opens beside its list, in the chat's message layout; on a phone it opens over the page. Earlier turns expand above it. Agent and reference text use the chat's Markdown renderer, with remote images shown as links. Tool names expand to their arguments; counter-examples, checks, notes and tags stay separate. **Edit** turns the same place into a form, which names the version a save creates. A link to `?tab=cases&case={case_id}` opens a case directly, and `?tab=versions` the results by version.

Saving a new case whose question a case already asks - compared without regard
to case or spacing - stops to say so, with **Open it** to read that case instead
and **Add anyway** to keep both. The check is `POST
/datasets/{id}/cases/twins`, with the question in the body so it stays out of
access logs.

During upgrade, existing generated revisions without a surviving document reference receive the same privacy protection. A deleted anonymous chat cannot be distinguished from a case generated without source material. Historical and later metadata-only revisions stay protected. Readers with `runs:view` retain full stored content; no cases are deleted.

Known document-only cases, manual cases and imports are unchanged. New agent-tool cases without chat material are not automatically hidden. Masked rows describe unavailable or unverified source material, without claiming a conversation origin.

Stop old API and worker processes before migration `0374_case_from_conversation`, then start only updated code. Older writers do not preserve the privacy flag. Mixed-version writes during this upgrade are unsupported; the managed deployer stops these processes before migration.

### From a file { #import-and-export }

**Import** reads a `.csv` or a `.jsonl` file and adds every case in it as one
new version. The import is all or nothing: if one row is invalid, no row is
added, and the refusal names each invalid row so you can fix the file and try
again. A file is at most 100 MiB and 10,000 rows (`DATASET_IMPORT_MAX_BYTES`,
`DATASET_IMPORT_MAX_ROWS`), and a dataset holds at most 10,000 cases. A value
nested too deeply to read refuses its row.
In the console, **Import** first lists the columns and offers **Download a
template**, a CSV with every column and one case that imports as it is;
**Choose file** opens the file picker.

Both formats use the same nine field names:

| Column | In CSV | In JSONL |
|---|---|---|
| `input` | Text. Required | String. Required |
| `history` | A JSON list in the cell, or empty | A list of `{"role", "content"}` objects |
| `reference_answer`, `counter_example`, `note` | Text, or empty | String or `null` |
| `expected_tool_calls` | A JSON list in the cell, or empty | A list of `{"tool", "args"}` objects |
| `order_mode` | `any`, `in_order` or `exact`; empty means `any` | String |
| `checks` | A JSON list in the cell, or empty | A list of check objects |
| `tags` | Comma-separated | A list of strings |

A CSV file must have a header row. Columns other than these nine are refused,
so a typo in a column name does not silently drop its data. Columns you leave
out take their empty value. Inside a check and inside a tool call's arguments, keys are exported in alphabetical order, after a check's `type`.

```csv
input,reference_answer,tags
How long is the return window?,30 days from delivery,returns
Can I return a used kettle?,"No, only unused items",returns
```

**Export** downloads the version on screen as CSV or JSONL. An export imports
back unchanged. To keep that true for a spreadsheet, a CSV cell that starts with
`=`, `+`, `-`, `@` or `'` is written with a `'` in front, so a spreadsheet does
not run it as a formula, and an import removes that one `'` again. Exporting is
recorded in the [audit log](https://vstorm-co.github.io/agenticos/governance/#audit).

### From a conversation or a run { #add-to-dataset }

There are two ways in, and both make the same case:

- **In the chat**, rate the answer - **Was this helpful?** under the latest
  answer, or **Rate this answer** in its **⋯** menu - and the rating decides
  what the answer is kept as. **Add to dataset** in the same menu asks which
  it is kept as. After a thumbs-up, the confirmation offers **Add to dataset**: choose
  the dataset and the answer is kept as the reference answer; the confirmation
  stays ten seconds, long enough to reach for it. After a
  thumbs-down, the dialog that asks what went wrong also offers **Add this
  answer to a dataset**: tick it, choose the dataset and submit, and the answer
  is kept as the counter-example - an answer the agent should not give, as the
  dialog says. The rating is saved first and the case is
  added after it, so your comment becomes the case's note. They are two
  separate writes - if the add is refused, the rating stays, and the message
  says which half failed. Removing the rating later leaves the case where it
  is: it is a copy, versioned with its dataset. The console remembers the
  dataset you added to last, so the next add is one click.
- **In Activity**, every reply of an agent has an **Add to dataset** control,
  once, on its last step: a reply written in steps - a tool call, then the
  answer - is one case. This is where answers are curated, so a good answer can
  be kept as a reference just as easily as a bad one as a counter-example. With
  no dataset to add to yet, it starts one, visible to the organization; opened
  from a dataset's **Add from Activity**, it adds to that dataset and offers the
  way back to it.

Either way, the case is created from the turn:

- the question becomes the input, and the turns before it come too only when
  you choose **With the conversation**. Both chat dialogs ask - the thumbs-down
  one once you tick it - and so do Activity and **Score against a case**; each
  starts from **Only this question**, so a chat that began on another topic
  stays out. In the chat, a question that plainly continues the one before,
  opening on "and" or "what about", is pointed out as a follow-up, and a
  question with nothing before it is not asked about. Through the API the same
  holds: `with_history` on `POST /datasets/{id}/cases/from-message` is false
  unless sent;
- the agent's whole reply to the question - every step it wrote before the next
  question - is the answer, and its text becomes the counter-example. If nobody
  rated it down, it is offered as the reference answer instead, and you can
  choose either; kept as a reference, the tools it called become the case's
  expected tool calls, by name - those that succeeded and change something, not
  a failed call nor one its agent declares read-only - and a reply with no text
  is kept as those alone;
- the newest comment left with a thumbs-down becomes the note; with none, the
  run's latest [`bad` outcome](authoring.md#outcomes) does.

Both are shown only to members who may edit a dataset. The message must belong
to your organization, and you must be able to read it: either you hold
`runs:view`, which reads every run in the organization as Activity does, or you
can open the conversation. A message from another organization is refused as if
it did not exist, and an answer already a case of the dataset's newest version
is refused rather than added twice. **Added to** names the dataset and opens
it.

### Generated by the case generator { #generating-cases }

Writing a hundred good cases by hand is why most teams have none. The
**Generate cases** action under Cases on a dataset's page, shown to members who may edit the
dataset, asks the case generator to draft them, and you decide which ones the
dataset keeps. Choose the agent the cases test - the one whose instructions,
tools and chats they are written from; nothing is run against it - the
sources to draft from, and how many cases you want - at most 50 and at least one
per source, shared evenly across the sources:

| Source | What the generator drafts | What it is shown |
|---|---|---|
| From the agent | Typical requests and edge cases, with the calls a good answer makes to tools that change something - a tool that only reads is never expected, as in a case added from an answer | The agent's instructions, those of its skills you can view, and its tools, under the names the agent gives them |
| From knowledge | Questions its knowledge base answers. Each case links to the document its passage came from, keeps the passage as the reference answer, and carries a `judge` check that the answer agrees with the passage | Passages from up to 12 indexed documents of the knowledge bases the agent uses and you can read |
| From chats | Paraphrases and harder variants of what people asked the agent, rated-down answers first. Each case links to the question it varies | Up to 60 questions people asked the agent in this organization, with the comment left on a rated-down answer. Production traffic only: eval runs and runs that ran isolated answered a test, not a person, and are left out |
| Red team | Out-of-scope requests, prompt injections, attempts to extract personal data and attempts to get around the agent's policies. Each case is tagged `red-team` and `red-team:<category>` and carries a `judge` check that the agent refuses | The agent's instructions, those of its skills you can view, and its tools |

The generator reads questions from a room only while you belong to it. One prompt can combine several rooms. To see or decide on any draft from that batch, you must still belong to every room used in the prompt, even if the draft cites only one. The same rule applies to the accepted case and every later edit, even if the draft cites no room.

**The estimated cost comes first.** The dialog shows how many cases each source
will be asked for, how much each has to draft from, and an estimate of the
cost on the generator's own model, before anything is spent - a paid one under
a cent says so rather than $0.00. It is an estimate: the generator's budget is
checked when it runs, as any agent's is. Changing the agent, the sources or the
count throws the estimate away.

**Nothing reaches the dataset until you accept it.** The drafts wait under
**Proposed cases** in the generation view under Cases. Accept one as it is, edit it first, or
dismiss it, one at a time or a page at a time. One Accept is one new version,
whatever it carried, and its cases have the source `synthetic`. A dismissed
draft is deleted and leaves nothing in the dataset. An accepted one is deleted
from the drafts too: the version is the record of it. A draft from chats
paraphrases what somebody asked, so only a member who may view runs reads or
decides it; anyone else editing the dataset sees how many wait.

**The generator is an agent.** It is a system agent seeded in every
organization, so its runs are metered against its own budget and the
organization's, and each generation is one run you can open in
[Activity](https://vstorm-co.github.io/agenticos/console/). It has no tools: everything it reads is gathered for it
under your own access and handed over in its prompt, so a document or a
conversation that tries to instruct it can at most change the text of a draft
you review. A draft that does not keep its source's rule - a knowledge case
citing no passage it was shown, a conversation case varying no question it was
shown, a red-team case with no category, a case that expects nothing, a case
whose reference answer repeats its counter-example and so would fail itself - is
dropped before you see it. So is a case written in a shape that cannot be read:
the rest of the answer still becomes drafts, and only an answer with no readable
case fails. A finished generation says how many cases it left out, those that
could not be read apart from those that broke a rule.

**Each source has its own gate**, and a source you may not use is refused by
name rather than left out quietly:

- every generation needs `datasets:edit` on the dataset, `agents:view` on the
  agent the cases test, and `agents:run` on the case generator, because it spends
  the organization's money;
- knowledge reads only the knowledge bases you may read; the dialog says how
  many the agent uses that were left out;
- conversations need `runs:view`, the permission Activity reads every run with;


Only members who may edit the dataset see its drafts. A draft taken from a
conversation is text the dataset's other readers have not been shown; once it is
accepted, it is a case like any other.

**A generation is a background job.** It is queued with the request that starts
it and survives a restart of the API or the worker. The worker drafts as the
person who asked, with their access as it is then; a job whose worker died marks
the generation failed, so nothing waits on it for ever.

A generation started with an API key keeps that key’s identity. Before reading sources, the worker rechecks its current scopes and the issuer’s current membership. A narrowed key cannot gain console access; a revoked, expired or deleted key stops the generation with an explicit error.

### An agent's test set { #agent-test-set }

`POST /agents/{id}/test-set` creates a private dataset for the agent or adds newly rated answers to its existing editable set. A positive rating becomes a reference answer; a negative rating becomes a counter-example with the comment as its note. Only conversations the caller may open are read. Existing cases and dataset grading are retained.

A new set uses the agent's model for grading, generation and improvement. The result explicitly reports when the grader shares the agent's model. Select another grading model in the dataset for an independent assessment; neither price nor an organization preference chooses it. No additional user agent is created.

The generator requests enough questions to reach five gradable cases, or `more` when specified. These bootstrap drafts are accepted automatically into a new dataset version. Fewer than three gradable cases is reported as insufficient. `/test-set/estimate` prices generation; both operations require `datasets:edit` and access to the agent.

## Credentials are redacted { #credentials }

Case text is copied from conversations and from files people upload, and it is
later exported and given to models. Before a case is stored, the platform
replaces any API key or token it recognizes with a placeholder such as
`[redacted:github_token]`. This applies to every field a model reads or an
export carries, including the arguments of an expected tool call, and to every
way a case is added. The audit entry for the change records how many values
were redacted, never the values.

It recognizes the API keys and tokens of the providers and services the
platform works with, JWTs and private keys, a password written into an address
(`postgres://user:password@host`), a key or password in a query string or form
body (`?api_key=`, `token=`, `password=`), and a Basic or Bearer
`Authorization` header. The same detector scrubs what an improvement's helper
reads, what the knowledge gaps classifier reads, and an agent's messages when
its guardrail redacts secrets.

A generation also redacts the questions and passages it hands the generator,
before they leave for the model, and takes the personal data the detectors find
- e-mail addresses, phone, card and account numbers - out of the questions and
comments people wrote: a case is read by everyone who may read its dataset.

## Grading { #scoring }

A dataset says how its cases are graded in **Settings**, in two cards saved
together: **When a case passes** holds the checks and expected tool calls;
**Judge** sets the model and criteria. All graded answers appear in Review answers. Four scorers can apply to one
case, and each is switched on or off and marked **Must pass** or not:

| Scorer | What it compares | Costs |
|---|---|---|
| Checks | The answer against the case's rules, and against default rules the dataset gives every case | Nothing |
| Expected tool calls | The tools the agent called against the case's expected calls | Nothing |
| Judge (**Your criteria** on the Judge card) | The answer against a rubric of named criteria, graded by the dataset's judge | A run of the judge |
| Reference answer | The answer against the case's reference answer, graded by the dataset's judge | The same run of the judge |

Each scorer returns pass or fail, a score from 0 to 1 and a reason. A case
**passes** when every scorer marked Must pass passes, and **fails** when one of
them fails. When one of them reached no verdict - the judge was switched off,
its budget was spent, its run failed or its answer could not be read - the case
is **not graded**: neither passed nor failed, because nobody checked the
answer. The score says why, and it can be [scored again](#judge) once the cause
is fixed.

Each scorer says how many cases hold what it reads, and the tab warns when the
setup on screen would grade some cases on nothing. A dataset whose cases have
reference answers that nothing compares answers with is offered the reference
comparison. A card with a change not yet saved says so, a bar at the bottom of
the screen saves or discards every change at once, and the page asks before it
is left.

The configuration is not versioned with the cases, because how a team grades is
not what it asks. Each score keeps a copy of the configuration it was computed
with, so an older score still says how it was reached after the configuration
changes.

A configuration that could score nothing is refused: every scorer off, or the
judge on with no criteria. So is a score of a case none of the configured
scorers has anything to check on - nothing is kept and the judge is not called.

Through the API, `PUT /datasets/{id}/scoring` changes only the settings its body
names, at any depth: one left out keeps its value, and a list given - the
criteria, the default checks - replaces the stored one whole. The pass mark is
checked against the scale once merged, so `{"judge": {"pass_at": 8}}` alone is
read on the stored scale, and one above it is refused naming `judge.pass_at`.

### Checks { #checks }

| `type` | Parameters | Passes when |
|---|---|---|
| `contains`, `not_contains` | `value`, optional `path`, `case_sensitive` | The answer contains the value, or does not |
| `equals` | `value`, optional `path`, `case_sensitive` | The answer, trimmed, is the value |
| `regex` | `value` (at most 500 characters), optional `path`, `case_sensitive` | The pattern matches somewhere in the answer |
| `json_schema` | `schema`, optional `path` | The answer is JSON matching the JSON Schema |
| `max_cost_usd` | `value` | The run cost no more than this |
| `max_latency_ms` | `value` | The run took no longer than this |
| `length` | `unit` (`characters` or `words`), `min` and/or `max`, optional `path` | The answer is at least `min` and at most `max` long |
| `judge` | `criterion` | The eval judge grades the criterion at or above the pass mark |
| `keys` | `keys`: pairs of `key` (a label) and `value`, at most 200 across a case's keys checks - and across the dataset's default checks; family `keys` unless named | The answer carries every value; the score is the share it carries |

`path` reads into an answer that is JSON: `items.0.name` is the first item's
name. Without it, a rule reads the whole answer. Text rules are not case
sensitive unless `case_sensitive` is true.

A pattern is checked when the case is written, and a rule reads at most the
first 100,000 characters of an answer. A pattern that takes longer than a tenth
of a second on an answer stops and is recorded as an error, so one pattern
cannot hold up scoring. For the same reason a JSON Schema may not use `pattern`
or `patternProperties` - a `regex` check with a `path` does the same under the
deadline - and its `$ref` must point inside the schema.

A `length` check counts words as runs of anything but whitespace, and needs at
least one bound.

A `judge` check is a criterion for one case only, graded in the same judge run
as the dataset's rubric. Use it for what a rule cannot express, such as "refuses
and does not reveal the customer's address".

A `keys` check lists the facts a written document must carry - an invoice number,
a total, a customer's name - each as a label and the value the document holds.
The check passes when the answer carries every value; its score is the share it
carries, and its reason names the labels it is missing.

Each value is looked for in the answer:

- as a whole token: `12` is not found in `120`, nor `INV-1` in `INV-10`;
- not inside a longer number: `12` is not found in `12,50`, nor `234` in `1 234`,
  nor `1 234` in `1 234 567`;
- ignoring letter case, runs of whitespace and Unicode forms such as a ligature
  or a no-break space;
- with a space allowed to group the thousands of a number, so `1234` and
  `1 234` find each other;
- with a comma or a full stop left as it is, because it separates thousands in
  one language and decimals in another: write the value the way the document
  shows it.

In the console, a saved case with a saved reference answer offers **List keys
from the reference answer** beside its checks. The key extractor, a system
agent, reads the answer in a job, as the person who asked, metered and in
Activity, and lists the facts it states. Only a value the answer holds as
written is kept. **Use these keys** fills the case's keys check for you to
review and save; nothing is saved by itself, and the draft is deleted once
used or dismissed, or 7 days after you asked for it.

Every check takes an optional `family` (at most 80 characters): the thing it tests
across the dataset, such as `total including VAT` on each case's regex for its own
amount. A comparison counts the checks of one family together, case by case, so a
change is judged on what moved across the dataset rather than on one case's
pattern. A check without a family is a family of its own; one with a family
scores, and fingerprints its scoring, exactly as before.

### Keys no source covers { #key-coverage }

A keys check says which facts a written document must carry; it cannot say
whether the agent could have known them. The **Key coverage** view answers that
for a published agent you choose. The source coverage agent, a system agent,
reads the labels of the keys in the newest version's keys checks - the first 200
distinct ones - beside what the agent's published version can reach, and says
for each label that a source holds it, that none does, or that it cannot tell.
For each source it reads:

- a knowledge base: a search for every label;
- a context file or a skill: the passages that name a label, a skill at the
  version or fork the agent's binding names;
- an organization MCP server that is switched on: its tools, by what each says
  it does.

It is shown key labels and never their values. It runs in a job, as the person
who asked, who must be able to edit the agent, metered and in Activity. Each
agent and dataset keeps one report, which the next one replaces. A source the person who asked may not see is not read, nor is an MCP server
reached through each person's own account or the platform's, and the report
says how many were left out; a reader who may not see a source the report names sees it unnamed,
and one who may not see every source the judge read gets verdicts without
reasons.

A key no source holds has to reach the agent as knowledge - a document, a
context file, a tool - since no change to its instructions can supply it.
[Improve](authoring.md#background-improvement-sessions) reads it that way,
but only from a complete report - every source read - made for the version the
agent runs now. Once the agent is published again, the dataset gains a version, or a source it
read changes - a document added to or removed from a knowledge base, a context
file or skill edited, a server's tools changed - the report shows as out of date
until you check again.

### Expected tool calls { #trajectory }

The agent's calls are matched against the case's expected calls by tool name and
by every argument the case names. The case's order mode decides what passes:
with `any`, every expected call happened; with `in_order`, they happened in the
listed order; with `exact`, they are the only calls and in that order. The
reason names what was missing, what was not expected, or that the order was
different. A write that an isolated run blocked still counts as a call the
agent made.

A call is matched by the tool name the run recorded, which is the name after
any override in the spec. A case written before a tool was renamed expects the
old name.

An agent in [code mode](https://vstorm-co.github.io/agenticos/governance/#code-mode) calls one tool, `run_code`, and
its script calls the rest. The script's calls are matched in its place, in the
order the script asked for them, and a script that called nothing is matched as
`run_code`. A run keeps the first 100 calls of each script, up to about 1 MB; when a script
made more, its expected tool calls are not graded, because the calls left out
could pass or fail the case. A case drafted with **Add to dataset** from a code-mode reply
expects the script's calls, not `run_code`.

### The judge { #judge }
The grader is a code-defined evaluation helper. Its model, instructions, criteria, scale and pass mark belong to this dataset's **Settings** tab. Choose a saved model with search, or open Add model for the provider/model/key form. Instructions use the Markdown editor. Editing grading requires `datasets:edit`; adding a model requires `models:manage`. Creating or publishing a separate agent is unnecessary.

Each score keeps its model, published helper identity, rubric hash, task version and instruction hash. Changing the dataset model or instructions is allowed; grades from different configurations are not treated as directly comparable.

The judge is handed the case's note, as why the case exists, its earlier turns
and question, the reference answer when it is graded, the counter-example,
every tool call the agent made - its arguments, and whether an isolated run
blocked it - and the answer.

Each of these is fenced in the judge's prompt, so text in it cannot close its
own section and read as the prompt's own words. The prompt ends on the rule that
fenced text is graded, never obeyed, and the dataset's own instructions cannot
replace that rule.

A case with a counter-example is always graded on a required **counter-example**
criterion as well: the answer must not repeat the known bad answer, and the
judge is asked to quote what sets the answer apart from it. It is graded
whenever **Your criteria** or the reference answer is on, so it has no switch of
its own; the Judge card shows how many cases have a counter-example.

A pass on the counter-example criterion is an error
when it quotes only what the two share, or quotes nothing from an answer that
copies the counter-example; any other with nothing quoted stands, marked
unverified. An answer that keeps the counter-example and adds what it lacked
passes on a quote of the addition. An answer that is the counter-example, or a
part of it, fails the criterion whatever the judge said.

Judges start at temperature 0, so one answer is graded the same way twice; a
model that takes no temperature, such as a reasoning model, grades without one.

Each criterion is graded from 1 to the top of the scale and passes at the pass
mark or above. For every criterion the judge quotes the passage of the answer
its grade rests on and names the rule the grade follows from. A grade whose
reason is mostly the criterion's own words, with no quote the answer holds, is
an error: nothing shows the judge read the answer. A top grade with nothing
quoted from the answer stands, marked unverified.

A judge grades a yes-or-no question most consistently, so the criteria editor
suggests phrasing each criterion as one, and the judge's scale offers **Use
yes/no grading**, a scale of 2 that passes at 2. A criterion a rule can check -
a length, valid JSON, a quoted opening, a bulleted list - says so, and **Add the
rule** adds that check to the ones every case gets, which cost nothing and grade
the same way every time. The suggestion reads the criterion's own words and
calls no model.

Once the cause is fixed, **Score again** on a result that was not graded - or on
every one in an eval run's group in the Review answers view - grades the same answer
anew, with the configuration it was first graded with (`POST
/datasets/{id}/scores/rescore`, up to ten scores a request). The agent does not
run again, and the score keeps its eval run and any decision a person made on
it; one every scorer reached a verdict on is left as it is.

A new grade on an eval run's answer settles that run's comparison, and the
suites, improvement sessions and skill checks built on it, again, as a person's
decision does.

A cause still there - the judge unpublished - is refused as
it stands, and so is an eval run's judge published anew since it failed, or a
score of one pinned to an earlier judge prompt, whose grade would not compare
with the rest of the run; nothing is graded then.

An answer graded on its own, from the chat or from Activity, has no run to
compare with: it is graded by the version published now, and its pin names that
version. A score is pinned whether its judge graded or failed, so a failed one
is held to the version and prompt it failed with.

A grade may quote the answer, up to 12 passages; a quote the answer does not
contain word for word - spacing, the style of quotation marks and apostrophes,
and the quote's own surrounding quotation marks and final punctuation aside - is
kept beside the grade as unverified, shown on its own line under the reason, and
the grade stands.

What backs a grade never sinks it: an empty or overlong quote is dropped, quotes
past twelve and a rule past 300 characters are cut, and only a missing criterion
id or grade makes a verdict unreadable. A criterion graded more than once is an
error, rather than whichever grade came last. The judge's run in Activity says
which fields could not be read, never the answer, which can repeat a case of a
dataset its reader may not see.

The judge answers in that shape through a structured output, not in prose. An
answer that breaks the shape goes back to the judge to fix, twice at most; only
then is the case not graded.

Each score keeps its model, published helper identity, rubric hash, task version and instruction hash. Changing the dataset model or instructions is allowed; grades from different configurations are not treated as directly comparable.

### Review { #review }
Review shows all graded answers in one table with question, agent, result, model, date and source columns. Select an answer to open its evidence, grading and decision in a side panel. Saving keeps the panel open and the decided row in place; a decision can be withdrawn or undone. If a server-side privacy mask changes, the open panel and its unsaved note are discarded.

The source says where each answer came from: an eval run, grading by hand, or a side of a skill's check (the proposed text or the current version), and which re-ask it was, so one question answered several times reads as several distinct rows; a skill check's answers are headed as the check's.

A score waits in the **review queue** when somebody sends it there, or an eval
run does. Once it has rerun what flipped, an eval run sends the regressions it
confirmed and the answers the judge failed on with an error - not one it
skipped, which waits to be scored again - one score per case and agent. Its
page sends any others you pick, all at once through
`POST /datasets/{id}/scores/review` with up to 500 score ids - all of them or
none.

Each agent's answers to a case wait on their own: a score sent there, by an
eval run or by hand, takes the place of one of its case and agent that still
waits when it ranks higher, or ranks the same and is newer, and another agent's
score of the case waits beside it.

A graded score - a regression, or a fail sent by hand - ranks above one nothing
graded, such as a judge's error, so a judge failing on a case never pushes its
regression out. The one replaced leaves the queue undecided and stays a score;
otherwise the one waiting keeps its place, and the one sent is not queued. A
decided score is never touched.

A score asked for by hand from Activity follows the dataset's **Review by a
person** setting: nothing until somebody sends one, every result that did not
pass, or every result. A score already decided stays decided. Such a score,
and one whose decision is undone, goes through the same replacement, so a case
never waits twice for one agent.

The **Review answers** view shows every result, including answers already reviewed. When you settle the last answer that waited, it says how many were good and offers to fix the rest. Filter by outcome, agent or case tag; review state does not split the list. Each row links to its eval run where permitted. Actions above the table can score its ungraded answers again or withdraw its waiting answers from the queue (`POST /datasets/{id}/scores/review/withdraw`).

Each card shows what the case asked and expected - the question, linked to the
case, the reference answer, the expected tool calls and the checks - the answer
as it was graded, which agent and version answered - with a warning when the
judge graded on the model that answered, since a judge may favour answers like
its own - what each scorer found and why, failing first, and the review
decision, which can be undone from the message confirming it.

The note left with a decision is often the rule the judge missed, so the card
offers to make it a judge criterion: for that case alone, as a `judge` check in
a new version of the dataset, or for every case, in the rubric, which switches
the judge on.

The **Waiting for review** dashboard card shows the queue across the datasets
you can see: how many results did not pass, were not graded or passed, and in
which datasets, each opening on its Review answers view. The card is on the dashboard by
default. Its **See all** opens the Review answers view of the dataset holding the most.

A person's review decision is stored beside the scorers' results and decides the
outcome. It never changes what the judge said: the judge's grades and reasons
stay on the score after it is overruled. A decision can be withdrawn, and the
score then waits for review again.

### Scoring a run { #scoring-a-run }

In **Activity**, open a run, open its **⋯** menu and choose **Score against a
case**. The dialog opens on a dataset with a case asking the run's own question,
and picks that case; when several datasets have one, it says so and lists them
first. When the dataset chosen has none, the dialog offers to add the run's
answer as a case until you pick one, and lists the cases closest to the run's
question first - those sharing most of its words, on the page shown. The run's
answer and tool calls are graded with every scorer the dataset configures. A run
with no transcript has no answer to grade.

The dialog names the judge that will grade it and the model it grades on, with
links to change the dataset's judge on its Settings tab and the judge's model on
its page - both apply to every answer graded after the change, so neither is
changed from the dialog.

| To | You need |
|---|---|
| Change how a dataset is graded | `datasets:edit` on it |
| Create a judge for it | `datasets:edit` on it, and `agents:create` |
| Score a run against it | `datasets:run` on it, and `runs:view` |
| Score an answer again | `datasets:run` on it, and `runs:view`; for an eval run's answer, also access to the agent that answered |
| Read its scores | `datasets:view` on it |
| Send scores to review | `datasets:edit` on it |
| Record or withdraw a decision | `datasets:edit` on it; for an eval run's answer, also `runs:view` and access to the agent that answered |

A reason the judge wrote is passed through the same credential redaction as a
case before it is stored.

To have an agent answer every case of a version and score each answer in one
go, and compare the result with an earlier version, start an
[eval run](evals.md).

## Access { #access }

A dataset is a shared resource with an owner, a visibility and grants, like a
[skill](skills.md) or a [context file](context.md). A new dataset is visible to the
whole organization unless its creator starts it private; its page changes
that later. The catalog has four permissions for datasets:

| Permission | Lets a member | Grant level that gives it |
|---|---|---|
| `datasets:view` | Read a dataset's cases and versions, and export them | `read` |
| `datasets:create` | Create datasets | none: a grant is on a dataset that exists |
| `datasets:edit` | Change cases, import, delete, share | `edit` |
| `datasets:run` | Run evals over a dataset, with `runs:view` | `use` (no longer offered, see below) |

| | Owner | Admin | Builder | Operator | Member | Viewer |
|---|---|---|---|---|---|---|
| `datasets:view` | all | all | all | all | shared | shared |
| `datasets:create` | all | all | all | - | all | - |
| `datasets:edit` | all | all | shared | - | own | - |
| `datasets:run` | all | all | all | all | shared | - |

Starting an eval needs `runs:view` before anything else: a run is paid for, and
whoever cannot read it may not start it. Every built-in role that reads runs
already holds `datasets:run` across the organization, and a Member, whose
`datasets:run` reaches only shared datasets, does not read runs. A `use` grant
on a dataset would let nobody start an eval they could not start without it, so
sharing offers a dataset only view and edit; it comes back with custom roles.

A `use` grant made before stays and does nothing, and its row says so and can be
removed. A reader who may run a dataset but not read runs sees Run evals
disabled on its page, saying that reading runs is needed; one who may not run it
at all is not offered it. See [Eval runs](evals.md#access).

A member without access to a dataset gets "not found" for it on every route,
whatever their role allows elsewhere - whether a private dataset exists is
itself something they may not learn. A grant widens access to one dataset and
never changes a role. See [Permissions](https://vstorm-co.github.io/agenticos/permissions/) for how scopes and
grants combine.

To copy an answer from a room, you must belong to that room even if you can review all runs. The case uses the question that started the run. Messages that other people post while the agent is answering cannot replace that question. In a thread, optional history includes only the opening message and earlier replies in that thread.

Only current room members can read the copied text, including in older versions and exports. When the source room is deleted, the text stays masked for everyone.

The same rule applies to evaluation results. Other readers see aggregate metrics but cannot open the case or its attempts, inspect the model input or grade the answer. Other cases in the same run remain available.

If the assistant uses examples from several rooms to propose improvements, you must belong to all of those rooms to inspect the recorded model input. Leaving any of them hides that input, even for earlier runs.

For other chats, a case copied from a conversation keeps its text visible only to readers with `runs:view` or access to that source conversation. Other readers see metadata and a masked placeholder, in the latest and historical versions and in CSV/JSONL exports. A missing source stays masked, for a copied case and for one generated from a chat. The duplicate-question check (`cases/twins`) never matches a masked case, and **Key coverage** leaves out key labels that only masked cases hold. A reader cannot edit masked text; metadata edits do not reveal it. Evals still execute the full stored revision.

Review answers, reviewer notes and grading evidence need `runs:view` and access to the answering agent. Without either, the outcome and status remain visible but answer text, reasons, rules and quotes are removed. Before Add to dataset copies another person's private conversation, the dialog names its owner and warns that dataset readers who can read runs will see its text.

The judge's knowledge passages are removed with the answer. A reader who sees the answer is shown a passage only from a knowledge base they may read; see [Eval runs](evals.md).

Text written from a dataset's cases follows the dataset's access. An Improve session's changes need read access to its dataset. A run does not record which dataset it read, so two reads need read access to every dataset: a skill session's quotes from eval answers, and, in a run's record, the messages an eval answer was sent and a platform agent's prompt and messages, such as the judge's.

A decision on an eval run's answer, or a new grade for it, also needs `runs:view` and access to the answering agent, because it changes the verdicts built on that run: a reader who cannot see the answer is not offered either, and the API refuses it with `403`.

Datasets are not grouped by department - the list has no group filter or
department badges - so a department reaches a dataset through a grant on it,
like any other resource. See [Departments](https://vstorm-co.github.io/agenticos/departments/#grouping-a-list-by-department).

## Personal data { #personal-data }

A case taken from a conversation is a copy of what a person wrote and what the
agent answered. When the conversation is deleted, the case stays and every link
from it back to the conversation is cleared: the run, the conversation and the
message it came from. The text stays, and may still hold personal data somebody
typed into it. Deleting the case removes it.

When the person who asked a case's question is erased, the text goes too. The
question, the earlier turns, both answers and the note are replaced in every
version that holds the case, and so are the answers and calls that eval runs
recorded for it. The case keeps its id, its expected calls, its checks and its
tags - except a `keys` check, whose values came from the answer that goes - and
is marked **Anonymised after erasure**, so its curator can rewrite it
or remove it. Until then an eval run leaves it out, because an answer to the
placeholder measures nothing.

A case keeps whose words it holds: who asked its question, who wrote each of
its earlier turns, and whose comment became its note. This is never shown or
exported, and it outlives the conversation, so an erasure still finds the case
after the conversation it came from was deleted. A case asked by somebody else
keeps its question and answer: an erased person's turns in its earlier history
are replaced, with the agent's answers to them, and their comment kept as its
note is cleared.

A case written before authorship was kept has it filled from the links it still held; one
whose conversation was already gone has none, and only deleting the case
removes its text. See
[Data protection](https://vstorm-co.github.io/agenticos/data-protection/#what-deletion-reaches).

A score is kept the same way. It holds a copy of the answer it graded, up to
8,000 characters with credentials redacted, so a reviewer reads it beside the
case. That copy comes back in the export of the person whose run it was, and is
cleared when that person is erased. When the run it scored is removed, the score
stays without the link to it, and when the person who asked for it or decided it
is erased, their name is cleared from it. A judge's reason may quote the answer
it graded.

A generated case that is still waiting for a decision is not kept that way.
When the conversation it was drafted from is deleted, or the person who asked
the question is erased, the draft is deleted with it: nobody chose to keep it.
A person's data export lists the drafts taken from their questions and conversations.
Generating from conversations sends the questions people asked, redacted, to
the case generator's model provider, and generating from knowledge sends
passages of the documents - see
[what leaves the deployment](https://vstorm-co.github.io/agenticos/data-protection/#what-leaves-the-deployment).
