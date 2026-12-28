# Concepts

Five nouns. Everything in the product is built from them, and most confusion
about it comes from taking one for another.

```mermaid
graph LR
    S[Spec] -->|publish freezes| V[Version]
    V -->|an exposure admits a caller| E[Exposure]
    V -->|a trigger fires on a schedule or an event| T[Trigger]
    E -->|one execution| R[Run]
    T -->|one execution| R
    R -->|records| C[cost, tokens, version]
```

If you read nothing else on this page, read the first two.

## Spec

**The agent, as data.**

Instructions, a model profile, capability bindings, collection and skill
references, a budget, and who to tell when something happens. It is defined in
[`app/agents/spec.py`](https://vstorm-co.github.io/agenticos/reference/spec/) and validated by Pydantic.

An agent has exactly one *draft* spec, which the Builder edits and saves
continuously.

Each save checks the draft it started from. If another tab or a server-side
action changed it, saving pauses and your local edits stay on screen. Copy
anything you want to keep before choosing **Reload latest draft**. Then
reapply those edits to the latest version; a stale save cannot overwrite it.

For a published agent with draft changes, choose **More → Discard draft** to
reset the draft to the latest published version. This discards unpublished
edits without creating a version or moving any environment. If another edit or
publish lands before confirmation, the discard is refused. An agent that has
never been published has no version to reset to.

The spec keeps two rules, and they are what make it useful.

!!! abstract "References, never values"

    A spec names a model profile, a collection, a tool id. It never embeds a
    model string, a connection string or a secret.

    That is what makes it safe to commit to your own repository, and what lets an
    organization rotate a key without touching a single agent.

!!! abstract "Additive evolution"

    New fields get defaults, so an agent published today still loads after an
    upgrade. Removing or renaming a field is a migration, not an edit.

!!! info "An answer can be data"

    By default an agent answers in prose. Set **Answer format** to structured
    data, or `output_schema` in the spec, and it answers with an object of named
    fields instead: the model is asked for that shape, and an answer that breaks
    it is sent back to be fixed before the run ends. The API returns the object
    as `structured`, the chat and the channels show it as a JSON block, and an
    `agent.run` step hands it on.

!!! info "A template is a spec somebody already wrote"

    The [agent templates](https://vstorm-co.github.io/agenticos/first-agent/#3-build-the-agent) that ship with the
    platform are specs with everything a folder in an image can know: the
    instructions, the capabilities, and the skills to install. They name no
    model and no collection, because those are UUIDs nobody outside your
    deployment has - which is why an installed template is a draft.

!!! note "Categories and tags sit beside the spec, not in it"

    An agent row also carries editable **categories** and **tags** —
    organization-local labels for finding and filtering agents. Like an avatar,
    they change neither what the agent runs nor what its exported YAML means, so
    retagging needs no publish and no new version; they are record metadata, not
    a spec field.

    They stay out of the portable artifact, and this is the whole point of
    keeping them off the spec: exporting a spec emits no categories or tags,
    importing one leaves the target's existing categories and tags unchanged
    (the file carries none, so it neither clears nor overwrites them), and only a
    clone starts untagged.

## Export and import

In the agent's actions menu, **Export agent** lets you choose linked definitions
and content. YAML and JSON carry small configurations; ZIP moves Context text
and Skill files into verified archive assets. **Import agent** on the catalog
reviews the dependencies before creating a new draft. Choose **Create a copy**,
**Use an existing resource**, or **Skip** for each dependency. Existing resources
are never overwritten. Skipping a dependency removes its bindings from the draft.

Copies currently include Context, exact Skill snapshots and forks, model profiles
and private disabled MCP configurations. Knowledge bases, sandbox connections and
Vault secrets remain references requiring a destination choice. No secret values,
OAuth grants, resource sharing or active publication are transferred. URLs with
opaque parameters and custom transport headers also require destination setup.
Review instructions and file contents before sharing an export.

Text configuration files are limited to 4 MiB. ZIP uploads are limited to 512 MiB,
2 GiB expanded, with a 4 MiB manifest and a 16 MiB limit per text asset. ZIP
preparation and reviewed application run as durable worker jobs. Uploads, private
archives and transfer journals expire after 24 hours; a worker removes them.

The console restores the same transfer after a reload for its signed-in owner
and organization. Select the original ZIP again to restart an interrupted upload;
the declared upload size is kept separately from progress. Discarding an idle
transfer immediately frees its open-transfer slot and schedules its files for
expiry cleanup. Queued or running work must finish before it can be discarded;
already imported resources remain available.
Imports never publish, run an agent or start paid knowledge indexing.

## Version

**A frozen spec.**

Publishing copies the draft into a version. Environments decide which version
serves each surface, and runs record which version executed.

This is why *what did this agent do last Tuesday* stays answerable after a dozen
edits. It is also why a rollback publishes a **new** version copied from the old
one rather than deleting history — the timeline shows that a rollback happened,
instead of pretending the bad version never existed.

Draft saves, publications, rollbacks and environment changes are serialized for
one agent. A save that waits behind a publication remains the draft afterwards;
it is not overwritten by the publication. Concurrent publications get distinct
version numbers, and promoting the default environment keeps the agent's serving
version aligned with it. New runs can still start while a publication validates.

### Environments

**Environments** are named pointers at versions, and each says whether a publish
may move it.

!!! important "Publishing mints a version. Putting it somewhere is a separate decision"

    Publish used to repoint the default environment whatever it was, so fixing a
    prompt changed what the live bot answered with, in the same click, with
    nothing on screen saying so.

So an environment either:

- **waits to be promoted onto** — which is what `production` should do once there
  is a `dev` or a `staging` beside it; or
- **follows every publish** — which is what a `dev` somebody is iterating in
  usually wants, and what `production` does while it is the only environment.

Two consequences worth stating:

1. The **first** publish creates `production` on the version it just minted,
   because an agent with no environment has nowhere to run at all, and it follows
   publishes until somebody pins it. An environment added later waits to be
   promoted onto unless it is told otherwise.
2. A **rollback lands the same way** as a publish — it *is* a publish of an older
   spec. So putting an old version back in front of people is one click on its
   history row (promote), not a side effect of restoring the draft.

A channel bot bound to an environment serves its version.
`Agent.current_version_id` is the default environment's pointer, which is what a
surface naming no environment resolves through — so it moves when that environment
moves.

!!! tip "Versions do not have to go live all at once"

    An [environment](https://vstorm-co.github.io/agenticos/environments/) is a name pinned to a version, so
    `staging` can serve version 7 while `production` stays on 6. Publishing
    mints the version; putting it somewhere is a separate decision.

## Exposure

**Where an agent is reachable, and by whom.**

Web chat, an HTTP API key, a public link, a Slack or Telegram bot, an embedded
widget.

!!! success "Every surface goes through one runner"

    Budgets, approvals, the audit trail and the permission checks are identical
    whether a run came from the chat window or a Slack mention, because there is
    exactly one code path that executes an agent.

Channels have two rules worth stating on their own:

- **A bot answers as one agent.** It is a single identity in the chat, so binding
  a second agent to one bot is refused, and `@slug` is an alias for the agent
  behind it rather than a way to pick between several.
- **The run executes as the sender**, never as the bot. An unlinked chat identity
  is refused rather than run with no role, because a run nobody can be held to is
  worse than a run that did not happen.

### Archiving an agent { #archiving-an-agent }

Archiving an agent stops what runs for it, because an archived agent refuses
every run: its routines and watches are archived (provider webhooks removed), its
eval suites are paused, and its channel bindings and embeds are switched off. The
confirmation lists what will stop before you confirm. Only what was on is
touched, and each item is recorded. Somebody else whose routine or watch went
with it is told in the app. A watch belongs to its owner, so the confirmation and
the card below count other members' watches without naming them.

While it is archived, no routine, channel binding, embed or eval suite can be
created for it or turned on; restore it first.

An agent other agents delegate to fails their runs while it is archived. The
confirmation and the agent's Usage card name those agents, each a link to it;
one whose configuration you cannot read is counted, never named.

Its planned tasks are cancelled rather than paused, since the agent would refuse
them: the confirmation counts them, each task shows **Cancelled**, and restoring
the agent does not schedule them again. The card below lists them, each with a
link to its board, where it can be scheduled again. A task on a board you cannot
see is counted there, never named. A task left planned by an earlier archive is
cancelled when it comes due.

Restoring the agent restores the agent. Its routines and watches come back
paused - a watch whose owner already has as many as allowed stays archived - and
everything else stays off. The agent's page then shows a **Turned off when
archived** card: tick what is still needed and turn it on, or turn all on. Each
item goes through its own checks, so a routine acting as its creator waits for
them, and a binding or an embed needs permission to publish the agent.

[Housekeeping](https://vstorm-co.github.io/agenticos/governance/#housekeeping) suggests archiving a published agent
nobody has run for 60 days, and deleting a draft that was never published or an
agent archived long ago that was never used. The Agents page lists them under
**To review**.

## Trigger

**When an agent runs with nobody at the keyboard.**

Like an exposure, a trigger is operational state beside the agent rather than part
of the spec. You add, pause and remove one without minting a version, and it is
not exported in your YAML — it carries things a spec cannot, such as a subject and
when it last fired.

### It runs as a person

A triggered run executes **as the member who created the trigger**, re-resolved
every fire, never as an invented service user. It is the channel-mention rule
again, for the same reason.

When that member can no longer run the agent — they left the organization, or
their grant on it was revoked — the trigger **disables itself and records why**,
rather than retrying a refusal for ever.

### It is not that person's conversation

The creator lends a fire their **authority**: their role and their grants. They
do not lend it their **identity**. Nobody is listening to an unattended run, so
it answers to no identified person, the same as an embedded widget visitor. These
per-person stores are closed to it:

- [Memory](https://vstorm-co.github.io/agenticos/reference/capabilities/#memory-files): every tool answers that the
  conversation has no memory.
- [Past conversations](https://vstorm-co.github.io/agenticos/reference/capabilities/#conversation-search): both
  tools refuse.
- A [personal MCP binding](mcp.md#whose-account-a-binding-speaks-through): the creator's own Notion or mailbox is absent, and the agent is told why.
- [Artifacts](https://vstorm-co.github.io/agenticos/reference/capabilities/#artifacts): `publish_artifact` still publishes, and the page is
  private to the creator, but `read_artifact` refuses, so a fire republishes a
  whole page rather than editing one.

This is deliberate. A store kept for a person is read back to that person, and a
fire nobody started must not write into it on their behalf. A
[sandbox](sandbox.md) with `session_scope: user` keeps the same rule: a fire has
no workspace of its own there.

### Unless its creator lets it run as them

**Run as me**, a setting on the trigger, is the one exception, and only the
creator can turn it on, for themselves. A fire then reaches their memory and
their own MCP connections as their own chat does — the morning *tell me what
matters in my inbox* the default cannot do — on these terms:

- **A schedule reads and writes memory; an event only reads it.** An event's
  prompt carries a mail or a webhook body nobody vetted, and a note written from
  it would be read by every later chat as the creator's own.
- **Past conversations stay closed** either way.
- **Somebody else's edit turns it off.** Changing the message, the environment,
  the filter or the Teams channel of a trigger you did not create switches it
  off, so nobody rewrites what runs as you or sends its answer somewhere else. An administrator acting as you through impersonation, or a
  script holding your API key, cannot turn it on.
- **So does a new version you did not publish yourself.** A publish, a
  promotion or a rollback by anybody else turns it off - and so does one made
  through your API key or by an administrator impersonating you.
- **Resuming it and its end date are yours.** While it acts as you, nobody else can
  resume it, change or clear its end date, or raise or remove its failure and
  spending limits: they are refused until they turn Run as me off. Anyone who may
  edit it can still pause it or tighten those limits.
- **The record says so.** The run names the trigger that fired it, and every audit
  entry the fire records carries `via_trigger` with the member it acted as.
- **It may work on the creator's own computer.** With Run as me on, the creator
  can point the trigger at a folder on their computer, under **Work on**; each
  fire then works there through the [desktop app](desktop.md#work-on-this-computer).
  Turning Run as me off clears it, and a fire that does not act as its creator is
  refused the computer.

The rule decides how you design an agent that runs on a trigger:

| An unattended run needs | Use |
|---|---|
| Standing facts or preferences | The trigger's own prompt, a [context file](context.md) bound to the agent, or the creator's memory with **Run as me** |
| State kept from one fire to the next | A [sandbox](sandbox.md) with `session_scope: conversation`: every fire of one trigger appends to the same run-log conversation |
| A mailbox or another external service | A connection bound with the organization's account, or the creator's own with **Run as me** |

[Competitor monitoring](https://vstorm-co.github.io/agenticos/howto/competitor-monitoring/) and
[a personal assistant](https://vstorm-co.github.io/agenticos/howto/personal-assistant/) both meet this rule and show
the workaround.

### Everything else is an ordinary run

Because it goes through the same runner: the budget is enforced the same way, an
approval parks it the same way, the audit trail names it the same way.

It is stamped the `schedule` surface, so *how is this agent used* can tell an
unattended run from a person's. Each fire is its own run in Activity, and its
answers accumulate in one run-log conversation the trigger opens once — eagerly,
the moment the trigger is created, so it is a clickable item before it has ever
fired. A trigger can also have its agent's Teams bot post each answer to a team
channel, or to a group chat its creator is in
([Microsoft Teams](https://vstorm-co.github.io/agenticos/channels/#microsoft-teams)).

### Two ways to fire

=== "A schedule"

    Fires on the clock, one of two shapes:

    - An **interval** — "every N seconds", a minute at the finest, since a
      heartbeat claims the due ones once a minute.
    - A **cron** expression evaluated in UTC — `0 9 * * *` for 09:00 each day, or
      any five-field crontab. A six-field shape with a seconds column is refused:
      seconds are a cadence the once-a-minute heartbeat cannot honour.

    The service computes the next fire for each the same way, and a run that
    outlives its own interval finishes before the next fire rather than piling up
    on itself.

=== "An event"

    Fires on an arrival: a GitHub issue, an inbound email, or the catch-all API
    source — anything that can POST signed JSON, so a Zapier or Make code step, or
    a small script, covers whatever else you want to fire on.

    It arrives as a signed webhook the platform verifies against a per-trigger
    secret [sealed in the vault](https://vstorm-co.github.io/agenticos/secrets/), matched against an optional
    per-source filter, and then the agent runs with the payload appended to its
    prompt.

    An event has **no next fire** — nothing is due until a delivery lands — so the
    heartbeat never sees it.

    Adding a source is a value in one enum and a branch in one module. It changes
    nothing on the row.

### Run now

Any trigger can also be **run now**: one extra fire on demand that leaves its
cadence untouched.

It is *accepted* rather than awaited. The request answers as soon as the fire is
queued as a job for the worker — the same durable door a scheduled or
delivered fire goes through — and the run appears in the trigger's run-log
conversation as it happens.

So an agent that takes minutes does not hold the browser's request open until a
proxy gives up on it, and an accepted fire survives the API process that accepted
it.

Every schedule and event in an organization is listed together across its agents,
each filtered to the ones you may run — the same per-resource `agents:run` that
gates creating one.

!!! tip "They are called Routines in the product"

    The two families together are **Routines**: one umbrella name the nav, the
    chat sidebar, the onboarding and the Polish copy (*Rutyny*) all use, so a
    person meets one word wherever the feature surfaces.

    The org-wide list is `/routines`, and the dashboard carries a **Routines
    widget** — an addable card showing each routine's cadence, next fire, and the
    last run's outcome, cost and rating. The unattended half of an organization is
    visible at the same glance as the attended one.

[Triggers and schedules](https://vstorm-co.github.io/agenticos/triggers/) is the whole story.

## Run

**One execution.** It has a subject, a version, a surface, a status, token counts
and a cost.

**A run that fails still records what it spent.**

How it *ended* is a status of its own rather than `failed`, because an operator
filtering for problems should not have to wade through the platform working
correctly:

| Status | The run |
|---|---|
| `failed` | broke |
| `budget_exceeded` | reached a cap — a spending limit doing its job |
| `guardrail_blocked` | was refused by a [guardrail](https://vstorm-co.github.io/agenticos/reference/capabilities/#guardrails) |
| `loop_stopped` | kept repeating the same tool calls after it was warned, and was [stopped](https://vstorm-co.github.io/agenticos/governance/#step-limits) |
| `cancelled` | was stopped: the composer's stop button, a socket that went away, a delegation cancelled from above. On every surface, not only the streaming one |
| `awaiting_approval` | parked on an approval, and is **resumable** — its message history is stored, so the decision applies to the conversation it belongs to |

A run with status `completed` may still carry a **partial reason**: its answer
is not all that was asked. The reasons, in order of precedence:

| Partial reason | The run completed, but |
|---|---|
| `request_limit` | it reached its step limit and answered with what it had |
| `tool_calls_limit` | it reached its tool-call budget and answered with what it had |
| `goal_unmet` | the [completion check](https://vstorm-co.github.io/agenticos/reference/capabilities/#completion-check) never accepted the answer |
| `unverified` | the answer is unchecked: the edits were not tested, or the judge could not run |

The console shows it as a **Partial** badge. It is a mark on a completed run, not
a status of its own.

A run that parks *inside a delegation* stores one level per agent, each with its
own conversation, so approving continues the delegate that stopped rather than
starting its work again.

!!! note "A run can contain another run"

    A delegation gets an `agent_runs` row of its own carrying `parent_run_id`, so
    *what did the researcher cost this month* has an answer — while both share one
    spend ledger.

    There is deliberately no `delegated` status. `parent_run_id` answers "how did
    this run start"; the status answers "how did it end". Two questions.

### A run and its transcript

A run says what it cost. `messages.run_id` says what it *did*.

Every turn a run produced carries the run's id, so "the steps of this run" is one
query rather than a guess — which is what a drill-down from run history reads
through `GET /runs/{id}/transcript`.

That read is **authorized, not owned**. A colleague holding `runs:view` reads a
run somebody else started, because a run belongs to the organization rather than
to its starter. Another tenant's run reads as absent — the same 404 an unknown id
answers with — and a run that ran with no conversation says so with a null
`conversation_id` rather than an empty list.

It is a route of its own and not a filter on the conversation endpoint, so the
conversation endpoint itself stays owner-scoped. See
[Governance](https://vstorm-co.github.io/agenticos/governance/#what-run-history-shows).

`?scope=conversation` widens the same read to the whole thread the run sits in,
for a detail view that shows the run in context and scrolls to it. That is a
convenience rather than a reach: every turn a run writes carries its `run_id` —
the user's question included — so a holder of `runs:view` could already assemble
the thread by iterating its runs' transcripts. The detail read also carries
`prev_run_id` / `next_run_id`, the runs either side *in the same conversation*, so
stepping through a thread is two arrows rather than trips back to the list.

!!! warning "The link is a column, not a time window — and that is deliberate"

    Two runs started in one conversation interleave. Windowing messages between
    `started_at` and `ended_at` returns the first run's turns *and* the second's,
    and a run with no `ended_at` — cancelled, or still going — returns nothing at
    all.

    Both are wrong in a way the reader cannot see.

The prompt is written *before* the run row exists, because a build that refuses —
a deleted secret, a model profile removed in a deploy — must not lose what
somebody typed. It is linked as soon as there is a run to link it to.

Deleting a run nulls the column instead of deleting the turns: the words were
still said, and the conversation is where somebody reads them.

Linking a turn is not the same as writing one, and what each surface actually
writes is a separate question this column cannot answer, since it links rows that
already exist. The non-streaming surfaces are written by the runner rather than by
themselves, which is what made them uniform; the exceptions are under
[Surfaces](https://vstorm-co.github.io/agenticos/channels/#what-each-surface-records).

Run history filters on exactly this. `GET /runs` takes a comma-separated list of
statuses (`?status=failed,budget_exceeded`), because the operator's question is a
*set* of outcomes rather than one status at a time. An unknown status is refused
rather than silently matching nothing — an empty page must mean "no such runs".

### A run and what it handed the model

The transcript says what was asked and what came back. It does not say what the
model was **given** — which prompt, which tools, described how, under which
settings — and none of that is derivable afterwards.

What the model was told is the spec's instructions plus the platform's, plus
whatever a channel binding appended, plus the bound skills, plus whichever
[system reminder](https://vstorm-co.github.io/agenticos/reference/capabilities/) fired on that request. What it could
call is the capability registry plus the organization's MCP servers, minus
whatever [tool search](mcp.md) hid.

Reconstructing that from the stored spec would be a second implementation of the
builder, and a second implementation is a thing that disagrees with the first.

So it is **recorded rather than reconstructed.** The model the agent runs on is
wrapped, and each request is written down as it passes:

- the instructions and system parts;
- every tool definition exactly as the provider was handed it;
- the settings that were sent;
- one entry per request with its duration, tokens and what it asked to call next;
- the last request's whole message list.

What is stored is therefore what was sent.

`GET /runs/{id}/manifest` reads it back, authorized the way the transcript is —
existence resolved against your organization first, then `runs:view`.

!!! danger "Two things it deliberately does not do"

    It never records provider passthrough (`extra_headers`, `extra_body`), because
    that is where a provider credential rides and [the vault](https://vstorm-co.github.io/agenticos/secrets/) is the
    only place a secret is kept.

    And a run that never reached a model — stopped by a budget, blocked by a
    guardrail on the way in — records nothing and answers 404, because an empty
    document would claim the agent was given no prompt and no tools.

A record too large to keep is **trimmed rather than refused**, and says so. In
stages, each one measured: the messages go first, then the tool argument schemas,
then the tool descriptions, and last the prompt itself. Those two are cut to a
recognisable length rather than dropped, because an agent's own instructions and a
remote MCP tool's description are unbounded, and are what makes a record oversized
once the messages and the schemas are gone.

What survives whatever happens is the settings and the request waterfall.

A request that **failed** is an entry in that waterfall like any other, streamed or
not. It carries the exception's class and never its message, since a provider SDK
puts the failing URL — and therefore a key in its query string — in that string.

A response whose stream **ended before the provider's final event** is marked
`incomplete`. The run acts on it as if it were whole, and its status says
completed, so this mark is where a cut-short answer shows. Each entry also names
the request step it answered and which attempt it was. When a fallback or a retry
tried the step first, the entry lists those attempts — the model, whether it raised
or its response was rejected, and the exception's class — and a response a later
attempt replaced is marked `replaced`.

---

## Three more, because they are easy to confuse

### Capability vs tool

A **capability** is a unit somebody grants: `knowledge`, `web_research`,
`code_execution`. It may contribute several **tools**, and it carries the
configuration and the approval policy.

Approval resolves most-specific-first:

1. the tool's own override, then
2. the capability's mode, then
3. no approval, when neither says anything.

The Builder states the *outcome* in words rather than describing the rule, because
a rule the reader has to run in their head is a setting nobody dares touch.

See the [capability catalog](https://vstorm-co.github.io/agenticos/reference/capabilities/) for what ships, and
[Add a capability](https://vstorm-co.github.io/agenticos/howto/add-capability/) for a new one.

!!! note "MCP tools are the exception to all of the above"

    Tools that arrive from an [MCP server](mcp.md) are discovered at run time, so
    nothing declared them and nothing gates them.

### Collection vs skill

A **collection** is documents, chunked and embedded, and it is *searched*. The
model chooses what to look for; it can never widen where it looks.

A **skill** is a folder of Markdown — a `SKILL.md` and whatever files go with it —
and it is *read*. Its description is the only part the model sees before deciding
whether to open it, which is why a skill's description should say **when it
applies** rather than what is inside it.

The practical difference: retrieval costs an embedding call per search and returns
fragments. A skill costs nothing until it is opened, and then returns the whole
document.

An archived knowledge base or skill stays bound to the agents that name it, and
their runs skip it as they skip one that is gone. Restoring it takes effect on the
next run, with no publish in between.

See [Skills](skills.md) for the format and the comparison in full.

### Delegate vs inline specialist

An agent can hand part of a job to another agent. There are two ways to say who
that other agent is, they look alike in the Builder's own vocabulary, and almost
everything that matters about delegation follows from which one you picked.

A **delegate** is another published agent in the organization, referenced by
`agent_id` *and* `agent_version_id` — pinned. It is addressed by its slug, the same
handle a channel mention resolves.

An **inline specialist** is defined inside the parent's own spec: a name, a
description the parent's model reads before delegating, instructions, and — because
a summariser that cannot read the collection is useless — its own model, its own
capabilities, its own collections and skills, and its own step limit.

Which makes a specialist an agent in every way except one. Four things make
something an agent here:

| | A published delegate | An inline specialist |
|---|---|---|
| **Versioned** | yes — pinned, and a pin only moves when somebody moves it | **no** |
| **Permission-checked at publish** | yes — `agents:run` on that row | yes — the same scope, secret, collection and skill checks the parent's own bindings get |
| **Its own capabilities** | yes — its published spec's | yes — its own, plus what the parent shares |
| **Metered and capped** | yes | yes — by the run's caps, which is [what binds inside any delegation](https://vstorm-co.github.io/agenticos/governance/#delegation-spends-the-parents-budget) |

**The missing one is the version**, and everything a specialist cannot do follows
from it: nothing else can reference it, editing the parent changes it, it gets no
run row of its own, and it cannot delegate further.

A published delegate is reviewable and exportable. A specialist is a paragraph in
somebody else's spec.

So use a specialist for work that should not require publishing an agent —
"summarise this in three bullets" — and a delegate for a capability the
organization owns and reuses.

A third kind sits beside them: a **remote agent**, another vendor's agent reached
over A2A and registered in the organization by its agent card. It is called the
same way and billed against the same budget, but it is not versioned here — its
owner changes it on their side — so a reference names the registration rather than
a version. See [Remote agents over A2A](https://vstorm-co.github.io/agenticos/reference/capabilities/#remote-agents).

#### Dynamic specialists, and the way out

A third kind sits below the inline one: a **dynamic specialist**, invented by the
model at run time under
[`allow_dynamic`](https://vstorm-co.github.io/agenticos/reference/capabilities/#delegation).

The brief the model writes for it reaches the specialist as the user's request,
below the platform's own instructions, never as its system prompt
([instruction authority](https://vstorm-co.github.io/agenticos/security/#instruction-authority)).

It is a specialist that is not even written down in a parent's spec, and it is
persisted nowhere — keeping one would mean publishing an agent, and publishing is a
person's action.

That rule is a design rather than a limitation, and the thing that makes it one is
the exit: a person can **promote** a specialist to a draft agent.

Promotion works on an inline specialist in the Builder, and on a dynamic one from
the chat delegation panel while the run that created it is still on screen — the
only window a dynamic specialist's definition is legible, since it rides the
delegation's opening frame and nothing stores it after the turn.

It creates an ordinary draft from the specialist's instructions, model,
capabilities, collections and skills, owned by whoever promoted it and subject to
the usual `agents:edit` check. And it stops there: it does not publish, does not
pin the new agent as a delegate of its parent, and does not remove the specialist
it came from. Each of those is the next decision, with the normal validation in
front of it.

Without this exit, the only way to keep a good specialist was to copy its
instructions out of a chat log — which produces an agent whose provenance nobody
can see, exactly the untracked-agent outcome the persistence rule exists to
prevent.

!!! important "One notion of 'agent', used recursively"

    The risk this shape exists to contain is a *second*, parallel notion of agent
    — one that publish validation does not walk and the permission model cannot
    see. A specialist would have been the obvious place for it: it does not look
    like an agent, which is exactly why it is the tempting place to reach a
    collection nobody shared or a capability nobody granted.

    It is contained by refusing to write a second format. A specialist is a typed
    *subset* of the spec, using the same capability bindings, checked by the same
    recursive publish pass, and assembled by the same builder. One spec type, one
    validator, one builder, one Builder component — each used recursively. If any
    of those grows a second copy for specialists, the copy is the bug.

**A pin fails loudly rather than drifting.** A delegate whose pinned version no
longer exists fails the run and names the delegate. There is deliberately no
falling back to its current version: the reason to pin is that nothing changes
without a decision, and a silent upgrade is worse than a refusal because nobody
finds out.

The cost of that is paid in the Builder, which compares each pin against what the
delegate publishes now and offers to move it.

The publish dialog lists the agents that pin the one you are publishing.
Select the callers you want to move. They are republished in the same
transaction with the new version pinned, and their drafts take the same change.
Callers you may not republish keep their pin. The dialog counts callers you
may not see without naming them.

Through the API, `GET /api/v1/agents/{agent_id}/callers` lists them, and
`update_callers` on `POST /api/v1/agents/{agent_id}/publish` names the ones to
move. If one caller refuses, nothing is published. A caller whose default
environment is pinned gets a new version, but that environment stays where it
is, the same as for any other publish.

See the [`subagents` capability](https://vstorm-co.github.io/agenticos/reference/capabilities/#delegation) for the
ceilings and the tools, and
[Permissions](https://vstorm-co.github.io/agenticos/permissions/#delegation-is-not-a-privilege-boundary) for who may
delegate to what.

---

## Evaluation helpers { #system-agents }

Evaluation uses code-defined helpers for grading, generating cases and proposing improvements. They are configured with the dataset, and do not appear as agents to create or edit in the agent catalog. Architect and AgenticOS assistants remain ordinary product agents.

A dataset's **Grading** tab chooses the grading model, instructions, criteria and pass mark. **Settings** chooses the model and instructions for case generation and agent improvement, using the same model picker and Markdown editor as Agent Builder. Instructions initially come from the code-defined defaults. Changes require `datasets:edit`; adding a model also requires `models:manage`.

Queued generations, authoring requests and improvement sessions keep their admitted model and instructions. Editing settings affects later work. Historical helper identities and published versions remain in storage for run attribution, budgets and old pins; they do not consume the deployment's user-agent allowance.

### Isolation { #system-agent-spec }

Helpers run through the existing agent runner on the `eval` surface. Caller access, model credentials and budgets are checked before paid calls; costs and failures remain visible in Activity. Isolation blocks writes to production connections and keeps knowledge reads scoped to the requesting person. A helper cannot be exposed through chat, a channel, a schedule or delegation.

### Existing work { #retiring-a-system-agent }

Migration preserves the model and instructions of existing graders and queued work. Historical runs and suite pins retain their original identities. There is no organization-wide AI-assistance switch or grading-model setting; configure the dataset and use the existing permissions and budgets.

## Model profiles

A **model profile** is a named model backed by a stored key: `openai default`,
`OpenRouter prod`. Agents point at profiles, never at model strings.

That indirection is the point. Rotating a key, or moving every agent from one model
to another, is an edit to one profile rather than to forty specs.

A profile with no credential behind it is marked `no key` everywhere it appears,
because that is the one fact deciding whether the agent can run at all. Pickers do
not offer it and publish refuses it until it has a key again. A profile that agents
use cannot be deleted; see
[Changing a profile's key or endpoint](https://vstorm-co.github.io/agenticos/models/#changing-a-profiles-key-or-endpoint).

Prices come from [`genai-prices`](https://github.com/pydantic/genai-prices), which
Pydantic maintains, rather than from a table in this repository — a hand-kept table
cannot express tiered pricing and goes stale silently. A model the package does not
know is recorded at zero with a warning, and the run's total is flagged as a floor
rather than guessed at.

See [Models and providers](https://vstorm-co.github.io/agenticos/models/) for the twenty-seven providers, the
credential each one wants, and how fallbacks behave.

## Organizations

Every resource is filed under an organization.

Isolation is enforced by the **schema** — `NOT NULL` columns, check constraints,
unique constraints scoped per tenant — rather than only by the service layer, so a
missed `WHERE` clause is a constraint violation instead of a data leak.

The vault goes further: a secret's ciphertext is bound to the organization that
stored it, so a row copied between tenants cannot be decrypted.

## Recap

- A **spec** is the agent as data, holding references and never values.
- **Publishing** freezes it into a **version**, and an *environment* is a separate
  decision about which version people meet.
- An **exposure** is where it is reachable; a **trigger** is when it runs with
  nobody watching. Both are operational state beside the spec, not in it.
- A **run** is one execution, and it records what it cost even when it failed.
- Every surface, trigger and delegation goes through **one runner**, which is why
  governance is not something a caller can route around.

## Next

<div class="grid cards" markdown>

- :material-account-key:{ .lg .middle } **[Permissions](https://vstorm-co.github.io/agenticos/permissions/)**

    Roles, scopes and grants.

- :material-shield-check:{ .lg .middle } **[Governance](https://vstorm-co.github.io/agenticos/governance/)**

    Budgets, approvals, alerts, audit.

- :material-toolbox:{ .lg .middle } **[Capabilities](https://vstorm-co.github.io/agenticos/reference/capabilities/)**

    What an agent can be given.

- :material-connection:{ .lg .middle } **[MCP](mcp.md)**

    The tools nobody here has to write.

</div>

Also: [Models](https://vstorm-co.github.io/agenticos/models/) for providers and cost, [Secrets](https://vstorm-co.github.io/agenticos/secrets/) for why a
ciphertext cannot move tenants, and [Architecture](https://vstorm-co.github.io/agenticos/architecture/) for how the
code is laid out.
