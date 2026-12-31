# Environments

Publishing an agent mints a [version](concepts.md#version). An **environment** is
a name that points at one of them — `production`, `staging`, `dev` — so you can
try a new version somewhere before everybody meets it.

Without environments, publish and release are the same act. With them, they are
two decisions: minting the version, and putting it somewhere.

## What an environment is

A name, a version it is pinned to, and optionally its own tracing destination.
Every agent has a **default** environment, and that is what a plain surface gets
when nobody said otherwise.

| | |
|---|---|
| **Name** | Lower-case, hyphenated, up to 64 characters — it appears in URLs and becomes the tracing tag, so `Production (EU)` and `production-eu` must not be two things |
| **Version** | Which published version answers here. There is no unpinned state |
| **Tracks latest** | Whether publishing repoints this environment on its own. Off by default |
| **Tracing** | A Logfire write token from the vault, so this environment's runs land in their own project |
| **Test connections** | MCP servers and vault keys this environment answers with test ones — a sandbox CRM, a test mailbox. Named environments only |

!!! info "There is no environment without a version"

    An unpinned environment would be a name that answers with nothing, and the
    first message routed to it would fail a long way from the form that created
    it. Create one without naming a version and it starts at whatever the
    default serves.

## The workflow it is for

```mermaid
flowchart LR
    D[Draft in the Builder] -->|publish| V[Version 7]
    V -->|pin| S[staging]
    S -->|somebody tries it| OK{Good?}
    OK -->|yes| P[promote to production]
    OK -->|no| D
```

1. Edit the draft, publish. That mints a version and changes nothing anybody is
   using.
2. Point `staging` at it, and bind your test Slack bot or a private link to
   `staging`.
3. Try it against real questions.
4. Promote `production` onto the same version — one edit, no republishing.

Rolling back is the same move backwards: repoint `production` at the version
that worked. The old version is still there, still readable, still runnable.

An [eval suite](evals.md#suites) set to run on promotion checks each version
promoted onto its environment against the one it replaced, and tells its owner
when the result fails. On its own it reports; an environment that names it as a
[guard](#guarding-a-promotion-with-evals) waits for it to pass.

## Guarding a promotion with evals { #guarding-a-promotion-with-evals }

An environment can name the [eval suites](evals.md#suites) that **guard** it.
It then takes a version only once each guard has passed on that exact version,
over the dataset version, the scoring and the judge publication the guard is
pinned to, and under the
threshold it holds now - a pass from before the pin moved, or before the bar was
raised, does not count. A promotion that does not meet that is refused (`409`,
`PROMOTION_BLOCKED`), and the refusal names each guard and where it stands:
failed, inconclusive, did not run and why, still checking, out of date, not
checked, or paused.

A pass counts for the environment it was run beside: measured against the
version that environment serves now, and graded under the scoring of its pin -
one beside staging's version says nothing about replacing production's. A
paused guard holds the version back whatever it found before the pause.

A suite that guards an environment is **pinned** to the dataset version, the
scoring and the judge's published version it had when it became a guard. Editing the dataset - its cases, its
grading, its judge - stays open to anybody who may edit it, and does not change
what the guard checks.

The suite's panel says when the dataset or its judge has moved on, and
**Move the pin** (`POST /api/v1/agents/{id}/eval-suites/{suite}/pin`) moves the
guard onto the latest version, scoring and judge publication; it needs `promotions:override` and is
recorded as a change to the guards. A suite that stops guarding reads the latest
again, and one whose dataset has no cases yet cannot become a guard. A guard set
up before guards were pinned, on a dataset that had no cases then, is not
pinned: it holds every version back until somebody who may override promotions
pins it.

The judge - the dataset's own, or the Eval judge - stays at the publication it
had when the guard was pinned. A republished judge does not grade the guard
until the pin moves, and a pass graded by another publication does not count.
A guard pinned while its judge had no publication leaves the judge's criteria
ungraded until the pin moves.

The promotion dialog shows the same, and runs the guards that have not passed
on the version, each beside the version the environment serves now
(`POST /api/v1/agents/{id}/environments/{env}/gate/run`;
`GET …/gate?version_id=` reads the gate). A guard that needs the judge while
[AI assistance](governance.md#ai-assistance) is off says so, rather than
blocking without a reason.

An **override** promotes past the guards anyway. It needs
`promotions:override` - owners and admins hold it - and a reason of at least
ten characters, given by a person signed in as themselves, not through an API
key. The override, who
made it and each guard's result go to the audit log and onto the version in
the history, and each failing guard's owner is told.

Changing which suites guard an environment needs the same permission, since
taking a guard off lets through what it would have stopped, and so does
weakening what a guarding suite checks: a lower or removed bar in its threshold,
another dataset, another environment, or that environment's test connections. A
stricter threshold needs no override; it is recorded all the same, and a pass
under the old bar no longer counts. A suite that guards, or a dataset one
checks, cannot be deleted until it is taken off.

A guarded environment with **tracks latest** on does not follow a publish at
once: the publish runs its guards on the new version, and the environment moves
when all of them pass, recorded as promoted by the gate. One whose guards fail
stays where it is, and its row says it is waiting.

## `tracks_latest`, and why it is off

An environment with **tracks latest** on is repointed by every publish. That is
the right setting for `dev` and almost never right for `production`.

Off is the default deliberately: publishing mints a version, and deciding where
that version runs is a separate act. Coupling them means an unfinished edit
reaches a customer because somebody clicked Publish to save their work.

The one exception is the `production` a first publish creates. While it is the
agent's only environment there is nothing to promote from, so it follows
publishes; pin it once a `dev` or a `staging` sits beside it.

## Binding a surface to one

An [exposure](concepts.md#exposure) — a Slack bot, a widget, a hosted page, an
API audience — can name the environment it serves. Omitted, it gets the default.

That is what makes the split useful: a dev bot bound to `dev` serves whatever
`dev` pins, while the widget on your website stays on `production` until you
move it. One agent, two audiences, two versions, one set of books.

A page the agent publishes follows the same split. A run in a named environment
publishes an [app](artifacts.md#one-name-one-link) of its own, so trying
`dev` on the weekly report never republishes the page production readers open.
An environment with a run still working, or waiting for an approval, cannot be
removed until the run ends: deleting it would hand that run to the default, and
its pages to production's. The same holds while an eval run in it is queued or
running, which would otherwise go on against production's connections.

## Test connections

A version is the same spec wherever it runs, so `staging` would otherwise reach
the same CRM and the same mailbox as `production`. A named environment can
answer a binding with a **test connection** instead: an organization
[MCP server](mcp.md) with a sandbox one, or a capability's vault key with a test
key. The spec does not change, so promoting a version carries no test
credential with it.

| Binding | Replaced by | What the model sees |
|---|---|---|
| An organization MCP connection | Another organization MCP connection | The production connection's tool names, so staging and production are comparable |
| A capability's vault key | Another key of the same kind and purpose | Nothing: the capability never learns which key it was handed |

Every run in the environment uses them: a Slack bot bound to `staging`, an API
call naming it, a schedule, and every delegate those runs call. The tools a
test connection offers are narrowed by the production connection's allowlist,
the test connection's own and the binding's.

!!! warning "Off, never production"

    A binding can be switched off in an environment instead of replaced. So can
    one whose test side was deleted, disabled or lost its credentials: the
    binding goes dark there until somebody picks another test connection. The
    production side is never the fallback. A capability whose test key was
    deleted refuses the run rather than run without its key.

The default environment carries no test connections — it is what a surface
naming no environment runs, which is production. Both sides of an override must
be the organization's own, and a test key must be one the person setting it can
see. Only ids are stored; a test key stays in [the vault](secrets.md), and the
audit entry records how many overrides there are, not what they hold.

### In an eval

An eval runs the agent for real, so its tools would act for real: an agent that
sends e-mail would send one per case. A run started **isolated** — which is how
an eval runs, and how Improve answers with text nobody has accepted yet —
executes a tool only when that is safe:

| The tool | What happens |
|---|---|
| Reaches a test MCP connection of the environment | Runs, against the test system |
| Reads this deployment's own data: knowledge search, context files, skills, memory, the run's plan and workspace, delegation to this deployment's agents | Runs on the normal connection |
| Reads from outside the deployment: a web page, a web search, another system's agent, a chat platform, an MCP server that does not declare a closed world | **Not executed.** Recorded with its arguments; the model is told it is not available in an isolated run |
| Writes, on a test vault key | Runs only if its capability declares that the key alone picks the target; otherwise **not executed** and recorded |
| Writes, with no test connection | **Not executed.** Recorded as an intended call, with its arguments |

A read from outside is held although it changes nothing, because a URL, a search
query or a task for another system's agent carries whatever the model puts into
it. An isolated run executes text nobody has reviewed yet — the variants an
Improve search writes, a skill change under check — so such a read is a way to
send out what the agent can read.

**So an eval of an agent that uses the web does not fetch pages or search live**, and its answers can differ from production's
for that reason. A case answered [from its recording](#in-an-eval) still gets the
pages and results the original run read: replaying them sends nothing. A
`web_fetch` or `web_research` binding set to the model provider's own fetch or
search is built with this deployment's in an isolated run, so its calls are held
like any other. An agent in [code mode](governance.md#code-mode) keeps its
script tool: each call the script makes is decided here, one call at a time.

A test key stands in for a credential, but a URL or host in the capability's
config can still point the writes at production. So a swapped key lets a
capability write in an eval only when the capability declares
`test_key_isolates`, and the [catalog](reference/capabilities.md#what-an-eval-runs)
lists which do.

An MCP tool runs on a production connection only when its server marks it
`readOnlyHint: true` and `openWorldHint: false` — it only reads, and reaches
nothing beyond that server — and the connection is set to trust those marks. By
default it is not, because the marks are the server's own claim; trusting them
is the operator's decision ([MCP](mcp.md#in-a-test-environment-and-in-an-eval)).
A server that says nothing about its world is taken to reach the open one. A
capability's tool is run only when it is on the list the
[catalog](reference/capabilities.md#what-an-eval-runs) gives. **A tool that
declares nothing writes.** The model is told the call was not sent, and the
intended call is kept with the run for scoring.

An isolated run can also be answered from the recording of the run a case was
taken from - the calls its transcript kept. A call is matched by its tool, its
arguments and its order among identical calls, and gets the original result; a
call the recording does not hold is not executed and is recorded as divergent. A
run whose transcript lost a call is not replayed at all. An isolated run has
nobody to ask for an approval, so a call the agent gates is not executed either,
and is recorded as one that needed an approval.

A code-mode script is recorded as the calls it made: the replay runs the script
again, and each call is answered from the recording. A script recorded before
its calls were kept, or one that made more than its run kept, is answered whole.

## Trying it from the Builder

**Test**, in the Builder's header, opens a chat beside the Builder rather than over
it - the same chat as `/chat`, with streaming, tool steps, approval cards and
questions. It answers as the **draft**, with your unpublished changes, or as any
environment's version, and says which. Nothing is published to test the draft: it
must pass the checks a publish makes, and only somebody who may edit the agent can
run it. A run parked on an approval continues on the draft as it was when the run
started.

Every turn there is a **test run**: budgeted and recorded like any other, marked
`test` in Activity, and filterable there (**With test runs**, **Without test
runs**, **Only test runs**; `?test=true` or `false` on `GET /api/v1/runs`). The runs
that [try a workflow step on its cases](workflows.md#evals-for-a-model-step) carry the
same mark. The panel starts a new conversation, sends the last message again after an edit, and
keeps a few pinned prompts to rerun in one click. Its width, what answers and the
pins are remembered per agent in your browser. The chat frame sends `draft: true`,
or `test: true` with an `environment_id`, on each turn.

**Compare** puts two chats side by side - the draft and production, or two
environments - and the box above them asks both the same thing at once, so the
answers differ only by what answers. **What the draft changes** shows the draft
against the published version, as the same diff the version history draws.
Pressing <kbd>T</kbd> anywhere on the Builder, outside a text field, opens or closes
the panel.

## Tracing per environment

An environment can carry its own Logfire write token, sealed in
[the vault](secrets.md), plus a service name. Its runs trace into that project,
tagged with the environment's name.

This is what keeps a staging experiment out of the dashboard somebody watches
for production incidents — and it is per environment rather than per deployment
because the two are genuinely different projects.

Where the traces go is the environment's; *how much they carry* is the agent's.
An agent's [observability](reference/spec.md#observability) block has a `content`
mode: `full` records the message, the model's output and every tool argument;
`none` records timing, tokens, cost and tool names only. For a project over
health, legal or HR data, `none` is what keeps a copy of the protected content
from leaving the machine. The environment's token redirects the run but does not
override that choice.

A delegated agent's spans carry `pydantic_ai.root_conversation_id`, the id of the
conversation whose run delegated to it, so one query finds every model and tool
call made for that conversation. The attribute is an id and carries no content.
It is set only by the run that started the delegation; a value sent with a request
never reaches a span. It changes neither what a run costs nor how long its traces
are kept: cost is recorded per run in the platform, and retention is the Logfire
project's.

## What the default environment is not

The default is **managed by publishing**, not by this API. You cannot delete it,
rename another environment onto it, or hand-toggle which one is default.

Putting "what does a plain surface get" into two hands means they eventually
disagree, and the disagreement surfaces as a customer meeting a version nobody
released.

## Recap

- An environment is a **name pinned to a version**; every agent has a default.
- Publishing mints a version. **Putting it somewhere is a separate decision** —
  that is why `tracks_latest` is off for an environment you add; the `production`
  a first publish creates follows until you pin it.
- A **surface can name its environment**, so a dev bot and a public widget can
  serve different versions of one agent.
- **Rolling back is repointing**, because old versions stay readable and
  runnable.
- An environment can be **guarded by eval suites**: a version goes onto it only
  once they pass on that version, or past them with a reason and
  `promotions:override`.
- A named environment can answer bindings with **test connections**; a binding
  without one is off there, never production. In an eval, a tool that writes
  with no test connection is **recorded, not run**.
- The default environment is managed by publish, and deliberately not editable
  here.
