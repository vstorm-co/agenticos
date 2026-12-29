# The agent spec

The most load-bearing type in the platform: the Builder edits it, the database
versions it, the factory instantiates it, and clients export it to their own git
repositories as YAML.

Generated from the source, because the reasoning lives in the docstrings.

::: app.agents.spec.AgentSpec

## Variables

`{{name}}` in `instructions` is filled in when each run starts: a system variable
the platform knows (the date and time, who is signed in and their
[groups](../departments.md), the organization, the agent, the channel) or one of the agent's own `variables`. `time_zone` decides
which clock `{{current_time}}` reads. Publishing refuses a name that is neither.

`{{platform_name}}` is the name set under Admin → Settings → Identity, or `AgenticOS`
when none is set, and `{{channel}}` names the web console with it ("the AgenticOS
console"). See [what the deployment's name reaches](../deployment.md#identity). An agent that
defines its own `platform_name` variable keeps its value: the name became a system
variable after agents could define it.

`{{language}}` is the run subject’s saved account language, written as a language name (English, Polish, German, Turkish, French, Dutch, Brazilian Portuguese, Ukrainian or Bulgarian). It defaults to English when the run has no person or supported preference; unattended runs do not borrow the publisher’s language.

The person briefing treats this value as a fallback: explicit agent language requirements and user requests retain their instruction priority; otherwise replies follow the current user message, then the established conversation language when the message is ambiguous, and only then the account preference. Quoted sources and tool output do not set the reply language. Published instructions remain immutable: review and republish an older AgenticOS copy that explicitly mandates the account language if you want this conversation-first default; keep deliberate fixed-language agent instructions unchanged.

Four system variables read the platform rather than the request, and a run reads each
only when its own agent's instructions name it:

| Variable | What it holds |
|---|---|
| `{{automations}}` | This agent's routines and watches the person set up: schedule, next run, whether it is on, paused or stopped, and a last run's error |
| `{{waiting_for_user}}` | Approvals waiting for the person, their unread Inbox cards, and their tasks due today or overdue, in their own time zone |
| `{{user_connections}}` | The person's own and the organization's connected accounts and MCP servers, and whether each is connected, needs sign-in or is switched off |
| `{{user_role}}` | The person's role in the organization and the permissions it gives them, narrowed by an API key's scopes |

They are read as the person, under their permissions, and written in only where the
person alone reads the answer: their own chat, a direct message, or their own
scheduled routine. A group chat, a chat shared with anyone or by a link, a project chat,
a visitor, an API key, an event trigger and a run quoting what others wrote, such as
an agent filling a table column, get a line saying the state is not shown there.

A routine cannot read the Inbox, so its `{{waiting_for_user}}` says so and
lists tasks only. Delegates read the same values; a state variable the run's own
agent does not name renders empty. Lists stop at ten entries and say how many more
there are. An agent that defines its own variable of one of these names keeps it.

::: app.agents.spec.PromptVariableSpec

## Delegation

Two shapes, and [Concepts](../concepts.md#delegate-vs-inline-specialist) explains
which to reach for. `subagents` holds the first; the second lives in the
[`subagents` capability's](capabilities.md#delegation) own config.

::: app.agents.spec.SubagentRef

`external_agents` names remote A2A agents registered in the organization, which
[delegation](capabilities.md#remote-agents) calls beside these.

::: app.agents.spec.ExternalAgentRef

::: app.agents.spec.SpecialistSpec

## Budgets

::: app.agents.spec.BudgetSpec

## Alerts

::: app.agents.spec.NotificationSpec

::: app.agents.spec.AlertSpec

::: app.agents.spec.AlertAudience

## Model settings

::: app.agents.spec.ModelSettingsSpec

## Observability

::: app.agents.spec.ObservabilitySpec

## Speech to text

The provider, model, key and language an agent's dictation and inherited channel
voice notes are transcribed with, where they differ from the organization's. The
key is a vault secret id, never the key itself.
[ML services](../ml-services.md#which-engine-a-recording-reaches) has the order
they resolve in. A spec that carries this block cannot be imported into a
deployment older than the block: its spec refuses fields it does not know.

::: app.agents.spec.SpeechToTextSpec

## Voice

How the agent holds a [voice call](../voice.md): the realtime model, the vault
key, the voice and the call's own limits. Optional, and an all-empty block reads
as no block, so specs written before it load unchanged and `SPEC_VERSION` did not
move. Like the speech-to-text block, a spec that carries it cannot be imported
into a deployment older than the block.

| Field | What it holds |
|---|---|
| `provider` | A provider from the realtime catalog: `openai`, `azure`, `google` or `xai` |
| `model` | A realtime model of that provider. For Azure, leave it empty and use the two fields below |
| `deployment` | Azure only: the deployment name calls go to |
| `base_model` | Azure only: the catalog model that deployment runs, which decides its voices and its price |
| `secret_id` | The vault key calls are held with - an id, never the key |
| `voice` | One of the model's voices; empty uses the model's default |
| `language` | An ISO-639-1 code the agent speaks; empty follows the caller |
| `max_call_seconds` | The longest call, 60 to 3000; empty is 600 (10 minutes) |
| `voice_note` | Up to 1000 characters added to the agent's instructions in calls only |

Every rule that spans fields is checked when the version is published, not while
the draft is saved, because the Builder autosaves between picking a provider and
picking its model. Publishing is refused, naming the voice section, when:

- a provider is missing, or this deployment's catalog has no such provider;
- the model is missing or is not a realtime model the catalog offers for that
  provider (for Azure, the base model), or an Azure section names no deployment;
- the voice is not one of the model's voices;
- no key is chosen, or the key fails the shared check: its purpose is not the
  provider, its kind is not the provider's (`api_key`, or `azure_openai` for
  Azure), it belongs to another organization, or the publisher cannot see it;
- the language is not a code calls accept.

Capabilities a call cannot run do not block publishing; they are left out of
calls and the Builder lists them.

::: app.agents.spec.VoiceSpec

## System agents { #system-agents }

A [system agent](../concepts.md#system-agent-spec) - a judge, a case generator, a
gap drafter or classifier, the authoring assistant - is held to more. Saving its
draft refuses what it may never use; publishing it also refuses blank
instructions and a `max_tokens` below its kind's floor. It runs with what its
version may hold alone, and searches the knowledge bases its run is about.

::: app.agents.system_agents.unusable_parts

::: app.agents.system_agents.incomplete_parts

::: app.agents.system_agents.for_the_platform
