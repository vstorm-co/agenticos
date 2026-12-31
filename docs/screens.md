# Every screen in the console

Current screenshots from the Northwind Labs demo, captured on 2 November 2026 with AgenticOS 1.35.3. Company data, sales figures, deliveries and equipment are fictional. Prepared Visuals are labelled; no live CRM, ERP or machine connection is implied. Screens preserve the full application viewport.

## Where you land

### Dashboard

Your own view, the organization's arrangeable one, one group's and - for a deployment admin - the whole deployment's, chosen at the top. Runs, spend, service health and answer quality; each card is gated on the permission its own data needs, so a card whose primary read you cannot make is a card you are not offered.

![Dashboard](assets/screens/light/dashboard.webp?v=20261102-industrial#only-light)
![Dashboard](assets/screens/dark/dashboard.webp?v=20261102-industrial#only-dark)

### Chat

A prepared sales review with Revenue Pulse rendered by Visuals. Revenue, targets and team contribution change with the region and period filters. The conversation and dataset are seeded examples, not evidence of a model generating the dashboard.

![Chat](assets/screens/light/chat.webp?v=20261102-industrial#only-light)
![Chat](assets/screens/dark/chat.webp?v=20261102-industrial#only-dark)

## Building an agent

### Agents

The catalog. Every agent carries the version that is live, who may reach it, and whether a draft is waiting. An agent is configuration, not code - which is why this list is editable by whoever knows the answer.

![Agents](assets/screens/light/agents.webp?v=20261102-industrial#only-light)
![Agents](assets/screens/dark/agents.webp?v=20261102-industrial#only-dark)

### Agent templates

Templates by industry, over the catalog. Installing one creates a draft you finish and publish; nothing runs until you do.

![Agent templates](assets/screens/light/agent-templates.webp?v=20261102-industrial#only-light)
![Agent templates](assets/screens/dark/agent-templates.webp?v=20261102-industrial#only-dark)

### Skills

Know-how written once and shared by every agent bound to it - how refunds are handled, what the house style is. Edit it here and each agent bound to it is current on its next run.

![Skills](assets/screens/light/skills.webp?v=20261102-industrial#only-light)
![Skills](assets/screens/dark/skills.webp?v=20261102-industrial#only-dark)

### Skill gallery

Skills by industry. Installing copies one into your organization, where you can edit it - a copy, so upstream cannot change what your agents say.

![Skill gallery](assets/screens/light/skill-gallery.webp?v=20261102-industrial#only-light)
![Skill gallery](assets/screens/dark/skill-gallery.webp?v=20261102-industrial#only-dark)

### One skill

Open for editing, with its category. The name the model refers to is fixed at creation and cannot change; everything else here can.

![One skill](assets/screens/light/skill-detail.webp?v=20261102-industrial#only-light)
![One skill](assets/screens/dark/skill-detail.webp?v=20261102-industrial#only-dark)

### Context

Standing context every agent can draw on - a glossary, a policy, a brand voice. Injected into the prompt or read on demand, and current the moment you edit it.

![Context](assets/screens/light/context.webp?v=20261102-industrial#only-light)
![Context](assets/screens/dark/context.webp?v=20261102-industrial#only-dark)

## Inside one agent

The Builder, tab by tab.

### Build

Instructions, model and endpoint. The behaviour lives here rather than in code, in Markdown the model reads for structure - and the header carries `published` beside `Draft differs from agent v40`, which is the whole point: editing does not ship.

![Build](assets/screens/light/agent-builder.webp?v=20261102-industrial#only-light)
![Build](assets/screens/dark/agent-builder.webp?v=20261102-industrial#only-dark)

### Toolbox

Every capability as a switch - knowledge search, a browser, Python in a sandbox, charts, delegation - and the per-tool approval gate beside each. Configuration reaches only what code registered.

![Toolbox](assets/screens/light/agent-toolbox.webp?v=20261102-industrial#only-light)
![Toolbox](assets/screens/dark/agent-toolbox.webp?v=20261102-industrial#only-dark)

### MCP servers

Which connections this agent may reach, and which of their tools. The organization's list still bounds it; an agent can narrow inside that and cannot reach past it.

![MCP servers](assets/screens/light/agent-mcp.webp?v=20261102-industrial#only-light)
![MCP servers](assets/screens/dark/agent-mcp.webp?v=20261102-industrial#only-dark)

### Limits

One monthly cap and a step ceiling. The cap is checked before each model request, and the step limit catches the other runaway - a tool loop that is cheap per call and never finishes.

![Limits](assets/screens/light/agent-limits.webp?v=20261102-industrial#only-light)
![Limits](assets/screens/dark/agent-limits.webp?v=20261102-industrial#only-dark)

### Availability

Where this agent answers: the dashboard and the API always, plus any chat bot bound here. An agent is mentionable by `@handle` only on the bots it is bound to.

![Availability](assets/screens/light/agent-availability.webp?v=20261102-industrial#only-light)
![Availability](assets/screens/dark/agent-availability.webp?v=20261102-industrial#only-dark)

### Routines, on the agent

What it does with nobody typing, on this same tab - a schedule that can be paused, or an event trigger.

![Routines, on the agent](assets/screens/light/agent-routines.webp?v=20261102-industrial#only-light)
![Routines, on the agent](assets/screens/dark/agent-routines.webp?v=20261102-industrial#only-dark)

### History

Every version this agent has had. The one that was live in March is still readable, which is what makes a rollback a choice rather than an archaeology project.

![History](assets/screens/light/agent-history.webp?v=20261102-industrial#only-light)
![History](assets/screens/dark/agent-history.webp?v=20261102-industrial#only-dark)

### Visual map

The same agent as a graph: what reaches it, and what it reaches for. A dashed box is something nothing is attached to - a budget with no ceiling of its own reads as a gap rather than as a default.

![Visual map](assets/screens/light/agent-map.webp?v=20261102-industrial#only-light)
![Visual map](assets/screens/dark/agent-map.webp?v=20261102-industrial#only-dark)

## Workflows and tables

### Workflows

The catalog of automations, one card each: its status, who may reach it, whether a version is live and when it was last edited, with its runs, the editor and a copy a click away.

![Workflows](assets/screens/light/workflows.webp?v=20261102-industrial#only-light)
![Workflows](assets/screens/dark/workflows.webp?v=20261102-industrial#only-dark)

### The workflow editor

The canvas has the whole width: the graph as cards that say what each step is set to do or which group it belongs to, a step's settings in a dialog over it, and every step to add one click - or one right click - away. A loop shows how many steps its body holds.

![Workflow editor](assets/screens/light/workflow-editor.webp?v=20261102-industrial#only-light)
![Workflow editor](assets/screens/dark/workflow-editor.webp?v=20261102-industrial#only-dark)

### A loop's body

Inside a loop: the current company, the mapping that shapes its record and the step that collects the result. This local example processes three fictional company names without external credentials.

![Workflow loop body](assets/screens/light/workflow-loop-body.webp?v=20261102-industrial#only-light)
![Workflow loop body](assets/screens/dark/workflow-loop-body.webp?v=20261102-industrial#only-dark)

### Runs

Every run of one workflow, newest first: whether it ran the draft or the published version, what started it, when, for how long and at what cost. **Start a run** tests the draft with an input of your own.

![Workflow runs](assets/screens/light/workflow-runs.webp?v=20261102-industrial#only-light)
![Workflow runs](assets/screens/dark/workflow-runs.webp?v=20261102-industrial#only-dark)

### A run

One run, as it happened: the graph it executed with each step marked by what it did, the output it answered with, and every step it took, iteration by iteration.

![Workflow run](assets/screens/light/workflow-run.webp?v=20261102-industrial#only-light)
![Workflow run](assets/screens/dark/workflow-run.webp?v=20261102-industrial#only-dark)

### Tables

The fictional revenue pipeline in Kanban: one opportunity per card, grouped by stage. Agents and workflows can work on the same typed records; the board is the primary screenshot here.

![Tables](assets/screens/light/table-kanban.webp?v=20261102-industrial#only-light)
![Tables](assets/screens/dark/table-kanban.webp?v=20261102-industrial#only-dark)

## Knowledge

### Knowledge bases

Collections. Group related documents into one, then choose in chat which collections an agent may search.

![Knowledge bases](assets/screens/light/knowledge-bases.webp?v=20261102-industrial#only-light)
![Knowledge bases](assets/screens/dark/knowledge-bases.webp?v=20261102-industrial#only-dark)

### A collection

Its documents, their chunk counts, and anything that failed to ingest with the reason. Chunk boundaries are what a search matches against, so a document re-uploaded after a settings change is re-chunked.

![A collection](assets/screens/light/knowledge-collection.webp?v=20261102-industrial#only-light)
![A collection](assets/screens/dark/knowledge-collection.webp?v=20261102-industrial#only-dark)

### Parsing, per upload

The choice nobody else exposes: **PyMuPDF**, **LiteParse** or **LlamaParse**, the chunking strategy, chunk size and overlap, OCR and its language. Set on the collection and overridable on the next file you add - because a scanned rate card and a Markdown runbook do not want the same parser, and the wrong one is the difference between an answer and a refusal.

![Parsing, per upload](assets/screens/light/kb-parse-options.webp?v=20261102-industrial#only-light)
![Parsing, per upload](assets/screens/dark/kb-parse-options.webp?v=20261102-industrial#only-dark)

## Testing and improving an agent

These screens come from a second demo organization, Demo, and its Refund desk agent: an Acme store's refund and delivery questions, graded by checks and a judge. The questions are made up; the answers, grades and Improve sessions are real runs.

### Datasets

The test questions your agents are checked against. Every change to a dataset's cases makes a new version, so two eval runs are compared on the same questions or not at all.

![Datasets](assets/screens/light/datasets.webp#only-light)
![Datasets](assets/screens/dark/datasets.webp#only-dark)

### A dataset's cases

Each question with where it came from, how many checks it carries, and whether Improve uses it to write changes or keeps it aside to check the result.

![A dataset's cases](assets/screens/light/dataset-cases.webp#only-light)
![A dataset's cases](assets/screens/dark/dataset-cases.webp#only-dark)

### Grading

What makes an answer pass: the checks every case gets, which judge grades it, on which criteria and from what score. Checks cost nothing; each judge grade is a run on a model.

![Grading](assets/screens/light/dataset-grading.webp#only-light)
![Grading](assets/screens/dark/dataset-grading.webp#only-dark)

### A dataset's evals

Every run against this dataset as a pass-rate line per agent, each point coloured by whether it fixed or broke cases, and the runs listed under it.

![A dataset's evals](assets/screens/light/dataset-evals.webp#only-light)
![A dataset's evals](assets/screens/dark/dataset-evals.webp#only-dark)

### One eval run

The verdict first, in a sentence, then the pass rate before and after, what it cost against its estimate, and the cases that changed. An answer that came out differently when asked again is not counted as a change.

![One eval run](assets/screens/light/eval-run.webp#only-light)
![One eval run](assets/screens/dark/eval-run.webp#only-dark)

### An agent's evals

The same trend from the agent's side: every dataset it was run against, one line each, with Run evals beside it.

![An agent's evals](assets/screens/light/agent-evals.webp#only-light)
![An agent's evals](assets/screens/dark/agent-evals.webp#only-dark)

### Improve

Where an improvement starts: the answers people rated down, the failing test answers, how the test questions split between writing changes and checking them, and what the first step costs. Each later step is priced before you press it.

![Improve](assets/screens/light/improve-start.webp#only-light)
![Improve](assets/screens/dark/improve-start.webp#only-dark)

### Improve · Understand

What went wrong, sorted into what the agent can fix and what the knowledge base is missing, one card per question with the grades in words. The session stops here for you to look.

![Improve · Understand](assets/screens/light/improve-understand.webp#only-light)
![Improve · Understand](assets/screens/dark/improve-understand.webp#only-dark)

### Improve · Changes

The changes the helper wrote, as a diff of the agent's own text, with why and what each is based on. You can reword one before it is checked; the check measures your wording.

![Improve · Changes](assets/screens/light/improve-changes.webp#only-light)
![Improve · Changes](assets/screens/dark/improve-changes.webp#only-dark)

### Improve · Result

What the session came to: each attempt with how many questions it fixed and broke among those kept aside, what it cost, and which attempt to keep. Nothing goes live until a person accepts it.

![Improve · Result](assets/screens/light/improve-result.webp#only-light)
![Improve · Result](assets/screens/dark/improve-result.webp#only-dark)

### Knowledge gaps

Questions an agent searched its knowledge bases for and found nothing relevant to, grouped by topic. Nothing is added to a knowledge base by itself; a person drafts the document and adds it.

![Knowledge gaps](assets/screens/light/knowledge-gaps.webp#only-light)
![Knowledge gaps](assets/screens/dark/knowledge-gaps.webp#only-dark)


## What happened, and what is waiting

### Runs

The runs this organization made, each with its status, surface, model, person and cost. [Platform work](governance.md#what-the-dashboards-aggregates-show) is left out until you choose **Show them**. A run is the process: it starts, it can be stopped, and it leaves a record.

![Runs](assets/screens/light/activity.webp?v=20261102-industrial#only-light)
![Runs](assets/screens/dark/activity.webp?v=20261102-industrial#only-dark)

### One run, opened

Tokens in and out, cost to four decimal places, how long it took, and the timeline of every turn and tool call. The chat it happened in is one click away.

![One run, opened](assets/screens/light/run-detail.webp?v=20261102-industrial#only-light)
![One run, opened](assets/screens/dark/run-detail.webp?v=20261102-industrial#only-dark)

### Approvals

Everything waiting on a person, with what the agent intends to do. An approval is decided exactly once - a second decision on a settled one is refused, which is the detail that makes the gate worth having.

![Approvals](assets/screens/light/approvals.webp?v=20261102-industrial#only-light)
![Approvals](assets/screens/dark/approvals.webp?v=20261102-industrial#only-dark)

### Spend

What was actually spent, by period. By agent, [platform work](governance.md#what-the-cost-screen-shows) has a column of its own beside the cost of the agent's own runs. A budget is checked *before* the model request rather than tallied afterwards, so a run that breaches one stops mid-answer and still records its cost.

![Spend](assets/screens/light/spend.webp?v=20261102-industrial#only-light)
![Spend](assets/screens/dark/spend.webp?v=20261102-industrial#only-dark)

### Routines

What agents do with nobody typing - on a schedule, or when an event arrives. Those runs are budgeted, approved and audited like any other.

![Routines](assets/screens/light/routines.webp?v=20261102-industrial#only-light)
![Routines](assets/screens/dark/routines.webp?v=20261102-industrial#only-dark)

### A new event trigger

Naming the event that starts a run, over the routines list.

![A new event trigger](assets/screens/light/routine-event-trigger.webp?v=20261102-industrial#only-light)
![A new event trigger](assets/screens/dark/routine-event-trigger.webp?v=20261102-industrial#only-dark)

### Apps

Pages agents published - reports, small dashboards, summaries. Each one keeps its link when the agent publishes it again, and its earlier versions stay readable.

![Apps](assets/screens/light/apps.webp?v=20261102-industrial#only-light)
![Apps](assets/screens/dark/apps.webp?v=20261102-industrial#only-dark)

### One app

Northline combines a European supply map, delivery exceptions and assembly windows. Simulate a delay, filter inbound shipments and inspect a dependency. It is a prepared local planning App, without ERP or carrier connections.

![Northline](assets/screens/light/app-manufacturing.webp?v=20261102-industrial#only-light)
![Northline](assets/screens/dark/app-manufacturing.webp?v=20261102-industrial#only-dark)

### Motor Atlas { #motor }

A conceptual exploded motor assembly with selectable components, separation control, a fictional bill of materials and sample telemetry. It is an interactive explanation, not a CAD drawing, diagnosis or maintenance instruction.

![Motor Atlas](assets/screens/light/app-motor.webp?v=20261102-industrial#only-light)
![Motor Atlas](assets/screens/dark/app-motor.webp?v=20261102-industrial#only-dark)

### Revenue Pulse { #revenue }

An interactive sales review with revenue against target, pipeline, team contribution and upcoming opportunities. All totals are calculated from fictional demo rows; region and period controls work locally.

![Revenue Pulse](assets/screens/light/app-revenue.webp?v=20261102-industrial#only-light)
![Revenue Pulse](assets/screens/dark/app-revenue.webp?v=20261102-industrial#only-dark)

### Visuals { #visuals-in-the-conversation }

The prepared Revenue Pulse visual in the real chat renderer. It can be saved as an App; the screenshot does not represent a new model execution or live CRM access.

![Visuals](assets/screens/light/chat-hero.webp?v=20261102-industrial#only-light)
![Visuals](assets/screens/dark/chat-hero.webp?v=20261102-industrial#only-dark)

## The organization

### Organizations

Switch between them, manage members, and create new ones. Authority inside an organization is a membership row plus the permission catalog - there is no role column on a user.

![Organizations](assets/screens/light/organizations.webp?v=20261102-industrial#only-light)
![Organizations](assets/screens/dark/organizations.webp?v=20261102-industrial#only-dark)

### Members

One organization's people and their roles, with the monthly ceiling every agent in it shares and whether a conversation may waive its approvals.

![Members](assets/screens/light/members.webp?v=20261102-industrial#only-light)
![Members](assets/screens/dark/members.webp?v=20261102-industrial#only-dark)

### Roles

What each role may do, as the matrix the code defines. Sharing a single resource can widen access beyond the role; it never narrows it.

![Roles](assets/screens/light/roles.webp?v=20261102-industrial#only-light)
![Roles](assets/screens/dark/roles.webp?v=20261102-industrial#only-dark)

### Groups

Departments and teams. Share an agent, a knowledge base, a skill or a context file with a group and everyone in it can use it - people outside it cannot.

![Groups](assets/screens/light/groups.webp?v=20261102-industrial#only-light)
![Groups](assets/screens/dark/groups.webp?v=20261102-industrial#only-dark)

### Vault

Every key this organization has stored, sealed per tenant. Replaceable, never readable again; and rotating one is invisible to a published agent, which references the secret rather than its value.

![Vault](assets/screens/light/vault.webp?v=20261102-industrial#only-light)
![Vault](assets/screens/dark/vault.webp?v=20261102-industrial#only-dark)

### MCP servers

Connect any MCP server by URL and its tools become switches in the Builder. Connect it for the organization and every agent may use it; connect it for yourself and it stays in your own chat.

![MCP servers](assets/screens/light/mcp-servers.webp?v=20261102-industrial#only-light)
![MCP servers](assets/screens/dark/mcp-servers.webp?v=20261102-industrial#only-dark)

### Channels

The chat platforms this organization answers on - Slack, Teams, Telegram, Mattermost. A bot answers as one agent, bound from the bot's row here or on that agent's Availability tab.

![Channels](assets/screens/light/channels.webp?v=20261102-industrial#only-light)
![Channels](assets/screens/dark/channels.webp?v=20261102-industrial#only-dark)

### Sandboxes

Where this organization's agents run shell commands and keep files. An agent names a connection by id, so moving to another host is one edit here rather than a republish of every agent.

![Sandboxes](assets/screens/light/sandboxes.webp?v=20261102-industrial#only-light)
![Sandboxes](assets/screens/dark/sandboxes.webp?v=20261102-industrial#only-dark)

### Documents

The files agents are keeping for you. A workspace is scratch space - it is deleted with the conversation it belongs to, and is not a place to store anything durable.

![Documents](assets/screens/light/documents.webp?v=20261102-industrial#only-light)
![Documents](assets/screens/dark/documents.webp?v=20261102-industrial#only-dark)

### Your settings

Your profile and account, slash commands, memory, the sign-ins the browser agent keeps for you, notifications, API keys, MCP clients and the Architect - a tab each.

![Your settings](assets/screens/light/settings.webp?v=20261102-industrial#only-light)
![Your settings](assets/screens/dark/settings.webp?v=20261102-industrial#only-dark)

## Deployment administration

### Users

Everybody who can sign in to this deployment, and the app-admin flag that is separate from any organization role.

![Users](assets/screens/light/admin-users.webp?v=20261102-industrial#only-light)
![Users](assets/screens/dark/admin-users.webp?v=20261102-industrial#only-dark)

### All organizations

Every tenant on this deployment, with its owner, members and agents.

![All organizations](assets/screens/light/admin-organizations.webp?v=20261102-industrial#only-light)
![All organizations](assets/screens/dark/admin-organizations.webp?v=20261102-industrial#only-dark)

### System

Database, Redis, the vector store, model access and scheduled jobs - the same checks `agenticos cmd doctor` runs, on a page.

![System](assets/screens/light/admin-system.webp?v=20261102-industrial#only-light)
![System](assets/screens/dark/admin-system.webp?v=20261102-industrial#only-dark)

### Deployment

This deployment's own identity and policy: sign-up, invitations, notices, and what a first-time visitor meets.

![Deployment](assets/screens/light/admin-deployment.webp?v=20261102-industrial#only-light)
![Deployment](assets/screens/dark/admin-deployment.webp?v=20261102-industrial#only-dark)

## What is not here yet

Sign-in, the first-run onboarding and the in-product walkthrough are not captured yet.

## Recap

Each screen is shown in both themes, from one demo organization. `docs/assets/screens/capture.mjs` takes them all again against any running deployment, so a changed screen is a re-run rather than a hand-made picture.
