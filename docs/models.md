# Models and providers

!!! tip "Deciding rather than configuring?"

    This page is the machinery. [Choosing a model](choosing-models.md) answers
    *which* model an agent should use — open weights or closed, what actually
    drives the bill, and why the choice is reversible.

The template this platform grew from built one model from environment variables.

That stops working the moment several organizations share a deployment: each needs
its own key, its own default, and the ability to rotate either without a redeploy.

So a model is constructed **per run**, out of the database:

```
model profile → credential → unsealed secret → provider client → Model
```

Nothing about which model an agent uses lives in `.env`.

## Personal model keys

In the Builder's **Model access**, keep **Use the organization’s key** (the default), or select **Each user connects their own key**. Personal mode keeps the administrator's model and endpoint fixed. It supports API-key chat providers, without model fallbacks or per-conversation model overrides.

A signed-in member opens the agent in web chat and connects their key through the private form above the composer or in chat controls. Keys never enter messages, prompts or agent instructions. The same connection is reused across agents in this organization with the same provider and endpoint. A missing key blocks the run before a model request; authentication errors never switch to the organization's key. Replace the key in chat settings, or remove the connection in **Vault → Your model connection**. Saving a key does not test it against the provider.

The private-key form submits the expected profile, provider, endpoint and model shown to the user. If that destination changes before saving, the server refuses the key with a conflict; the form reloads the destination and clears the typed key before another attempt.

Personal mode currently excludes channels (private and group), widgets, hosted pages, HTTP API runs, schedules, triggers, background topics, voice, reviewers and separate capability models. Pause or remove active channels, public surfaces and routines before publishing this mode. Creating or reactivating an incompatible surface is refused, and the runtime enforces the same rule. Hosted pages and widget JWTs do not identify a signed-in member of the instance.

Delegation is supported in signed-in web chat. A personal-mode subagent must use the exact model profile selected on a personal-mode root agent. Organization-mode parents cannot spend personal keys, and personal delegates cannot select another model or endpoint. These limits are checked at publication, surface admission, promotion and runtime, including nested delegations and approval resumes.

Organization-mode delegates retain their own credentials. Inline specialists inherit their parent's mode; dynamic specialists in personal mode stay on their parent's configured model. Personal MCP access keeps its existing caller boundaries.

A missing subagent connection names the agent and model connection. Open that agent's chat settings to connect your key; ask its owner for access if it is not visible. The runner checks the delegation tree before model calls and checks again on resume. A key for another endpoint, another member's key or an approver's key never substitutes for the caller's missing connection.

Credentials are encrypted for their owner in the vault, and are deleted when their membership or user account is removed. Changing the approved endpoint requires a new connection. Rotating one member's key does not change another member's key or the shared model profile.

Impersonating another member never grants access to their personal model connections: requests to inspect, change or use their key are refused before vault access.

Private conversation history follows the approved model destinations, including fallbacks; see [chat history](console.md#chat) for switching connections and resuming waiting runs.

## A model profile

A row in an organization: a label, a provider, a model id, default settings, and
which [vault secret](secrets.md) to authenticate with.

An agent's spec names one by `model_profile_id`, and the run resolves it.

!!! tip "The model id is free text on purpose"

    There is a picker to help, but the field accepts anything you type.

    A provider ships something the morning after any list here was warmed, and a
    field that cannot express "that one" is a field people work around by editing
    the spec by hand.

### A profile an agent cannot run on

A profile can name a model that cannot hold a conversation: a text-to-speech model
such as `gpt-4o-mini-tts`, a realtime voice model, a transcription model, an image
model, a video model or an embedding model. An agent on one fails on its first turn. Text to speech, image
generation and transcription do not use profiles: each feature names its own
provider and model.

The platform knows these models from its own catalogs (the realtime voice, text-to-speech,
transcription, image, video and embedding lists). `GET /providers/model-profiles`
marks each profile with `chat_capable` and `output_modalities`, and
`GET /providers/{provider}/models` marks each suggestion with `chat_capable`.
Those two fields also read a provider listing that states what each model emits
(OpenRouter and the Hugging Face router do), when the API process has already
fetched it. That listing only changes what a picker offers. It never refuses a
publish, because another API process may not have fetched it. The console also
updates saved profiles when a listing arrives later. Provider aliases such as
`openai_codex` and `google_cloud` use the corresponding vendor catalogs. Then:

- The Builder's model panel, the reviewer and specialist pickers, the follow-ups
  and browser step model fields and the knowledge-base image-description picker do
  not offer such a model. If an agent already names one, the Builder still shows
  it, marked as not a chat model. For a member who can manage connections, the
  Builder also lists the others, marked and not selectable, so they can be
  removed.
- The chat's model picker and the Builder's form for adding a model do not
  suggest such a model, and refuse one that is typed in.
- Publish refuses such a model as the agent's model, a reviewer's, a specialist's,
  the browser step model or the follow-ups model, and names it. It also refuses a
  profile whose fallbacks include such a model. The same check runs on rollback,
  on the draft check, on the Builder's test run and when a capability is enabled
  from chat. A stored version on such a model still loads, but it cannot be
  restored while its profile names a non-chat model or lists one as a fallback.
  Point that profile at a chat model, or publish a new version.
- A run leaves such a fallback out of its chain, the same as a deleted one, when
  it was added to the profile after publish.
- A conversation that names such a model in place of the agent's own, from the
  chat or through the API, is refused before the run starts.
- A model that the catalogs do not classify, such as an Ollama model or a model
  released this morning, is allowed. An unknown model is not a refusal. A profile
  with its own endpoint (`base_url`) is never classified, whatever its model id:
  the catalogs describe the provider's own API, and an OpenAI-compatible server
  can serve a chat model under any name.

The proactivity model picker follows the same rule. The stable catalog check also
runs when proactivity is configured and whenever a profile is resolved for an
ordinary text request, including image description at configuration and worker
time. Old configurations still load; replace an incompatible model before using
them. Switching off remains possible. Azure deployment names are not classified
from the catalog's base-model IDs.

### The model a new agent starts on

There is no organization-wide default model. An agent's spec names its model,
and publish refuses a spec that names none.

A new agent that names no model starts on the organization's model when the
organization has exactly one model an agent can run on. That is a chat model with a
key, or a self-hosted one saved to run without a key, which publish accepts as it
stands, fallbacks included. It applies to every way of creating an agent: **New
agent** in the console, `POST /agents` without a `model_profile_id`, a template, a
copy of a draft that has no model, and a promoted specialist.

The Architect, the organization's assistant, chooses its own model when it
publishes: the first chat model that publish accepts, and never a model on a
[ChatGPT sign-in](#running-on-a-chatgpt-subscription). The Architect serves the
whole organization, and a sign-in is one person's subscription: runs by members who
may not see it in the vault are refused, and runs by those who may, such as the
organization's owners and admins, spend it. With only a sign-in, the Architect waits
for another model.

A sign-in somebody picks in its draft, or a model that falls back to one, stays
there, but is published only when somebody who may change the organization's
settings publishes it in the Builder. An
Architect already published on a sign-in keeps that model until somebody who may
change the organization's settings picks another under **Build > Model** and
publishes it.

The model is written into the draft, so the agent publishes without anybody opening
**Model**, and its history shows which model it was published on. A spec that names
a model keeps it. The draft then counts as using the model, so the model cannot be
deleted until the agent moves to another model or is deleted; archiving it is not
enough. To change only the model's key or endpoint, edit it in place
([Changing a profile's key or endpoint](#changing-a-profiles-key-or-endpoint)).

The draft stays without a model when the organization has none, or more than one.
Profiles that cannot run an agent do not count: a profile with no key, a
text-to-speech model and the other models in
[A profile an agent cannot run on](#a-profile-an-agent-cannot-run-on), and neither does a profile
publish would refuse, such as one that falls back to such a model. A model on
a [ChatGPT sign-in](#running-on-a-chatgpt-subscription) is never chosen for
somebody, because it is one person's subscription, but it counts as a model.

Nor is a new agent started on a model whose fallbacks include a sign-in among
the first three, the ones a run tries: when the model fails, the run of anybody
who may see the sign-in would fall back onto that subscription. The Architect
does not choose such a model either. An author may still pick one deliberately
and publish it.

Publish then refuses the draft with *No model selected - pick one under Build >
Model before publishing*. The refusal also marks the field (`model_profile_id` in
`details.fields`), and the console shows **Go to Model** beside it, which opens the
**Build** tab at the **Model** card.

### Changing a profile's key or endpoint

Agents name a profile by its id. To move a model to another key, another
endpoint or the other OpenAI API, edit the profile in place:
`PATCH /providers/model-profiles/{id}` changes `secret_id`, `base_url`, `api`,
`params` or `label` and keeps the id. Every agent on the profile uses the change
from its next run. Nobody has to republish anything.

In the Builder, **Key** lists the vault keys you can use for the selected provider. Opening the list refreshes it. If a saved key is unavailable, choose a replacement. Confirm the change with **Update model** to apply it to everyone using the profile. To keep the current profile intact, open **Profile settings**, enter a new **Name** and choose **Add model**.

An edit has the same rules as creation and needs the same `models:manage`
permission. A new key must be in this organization's vault, be visible to you,
and be stored for the profile's provider. A new endpoint checks the stored key in
the same way, because the endpoint is where the key is sent. A provider that needs
a key cannot lose it. A keyless provider with no key keeps an endpoint. A label
must stay unique.

If you change the endpoint and send no `api`, an API that was
only the old endpoint's default moves to the new endpoint's default, and an API
somebody chose stays. The audit log records `model_profile.updated` with the
names of the changed fields, not their values. You cannot change the provider or
the model id. Another model is another profile.

`models:manage` is therefore the authority to move every agent on a model,
including agents you cannot edit: a new endpoint receives their requests from
the next run. Owners, Admins and Builders hold it. A [custom role](permissions.md#custom-roles)
can give it to the people who manage the organization's models.

### A profile without a key

If you delete a key from the vault, its profiles stay with `secret_id` set to
null, and `GET /providers/model-profiles` marks them `missing_key: true`. A
profile saved with no key on purpose is different: a self-hosted model or a
gateway that authenticates nothing, on a keyless provider with an endpoint, such
as an Ollama on your network or an OpenAI-compatible server. It records that as
`runs_without_key` and keeps running. A gateway profile that had a key and lost
it is marked `missing_key` like any other. Then:

- Agent and chat model pickers do not offer it. If an agent already names it, the
  Builder shows it with a **no key** badge and tells you to give it a key.
- Publish refuses it and names the model. It also refuses a profile whose first
  three fallbacks include one with no key, because a run would skip it. A run on
  it fails with "no key configured".
- To repair it, open an agent on that model and choose a key under **Model**, then
  press **Update model**. Every agent on the model works again.

### Deleting a profile

`DELETE /providers/model-profiles/{id}` refuses a profile that agents use. The
answer is `409 IN_USE`, and `details.agents` lists each agent you can see, by id
and name. `details.hidden_agents` counts the agents you cannot see. A profile is
in use when an agent's draft, its served version or a version that an environment
pins names the profile anywhere: as the agent's model, a reviewer's or a
specialist's, or in a capability, such as the follow-ups model or the browser step
model.

Archived agents count, because unarchiving restores the version they
served. The refusal marks them `archived`: an archived agent cannot publish, so
delete it, or restore it and move it. Old versions that nothing serves do not
count. Move the other agents to another model first. To change only the key, edit the profile
instead.

### Fallbacks

A profile may list fallback profiles, tried in order. Only the first three are
used by the runner and checked at publish. One provider's outage should
not take an organization's agents down when it has a second key or a second
provider configured.

A request moves to the next profile when the provider refuses it - a 5xx, a rate
limit, a timeout, a lost connection - or when the model would silently ignore a
setting the request depends on, such as `stop_sequences` or
`parallel_tool_calls: false`; that one is skipped before anything is sent. Two
answers are kept, never retried on another provider:

- **A refusal** (`finish_reason` `content_filter`). The content was judged, not
  the provider; sending the same conversation to the next provider until one
  agrees is not what a refusal is for.
- **An answer cut off at `max_tokens`**. It already cost its tokens, and the next
  profile would pay them again for an answer just as long.

Each fallback profile is sent its own settings - its temperature, its token
limit, its caching - with the agent's `model_settings` on top, as the primary
is. Every run starts on the primary again; a fallback that served one request is
not remembered for the next. A streamed response falls back only before its
first event: once text has reached the reader, an error ends the turn.

The budget is checked before every profile is tried, not only the first, so an
exhausted budget stops the chain. A response the provider rejected after
counting its tokens is booked against the budget too. A personal ChatGPT plan
cannot be in a chain at all, and a personal sign-in fallback is used only in its
owner's own chat, never for scheduled or background work.

The run's manifest records every attempt, the profile that failed and why, and
the request waterfall and cost breakdown name the model that answered, priced at
its own provider's rates.

!!! warning "The run row names the primary"

    The run row is written before the first request, carrying the **primary**
    profile's label, provider and secret id, and keeps them if a fallback served
    the turn. So "which key is costing the most" counts a fallback's spend
    against the primary's key. Open the run's manifest to see which profile
    answered.

### Model settings

Per profile, and overridable per agent through the spec's `model_settings`:
`temperature`, `top_p`, `max_tokens`, `parallel_tool_calls`, `timeout`. See
[the spec reference](reference/spec.md#model-settings).

**Prompt caching is on by default**, through Pydantic AI's provider-neutral
`cache` setting. Every request of a run re-sends the instructions, the tool
schemas and the whole history, so the stable prefix and the conversation are
marked as cache breakpoints and each request reads the one before it from cache.
It applies wherever a provider takes explicit caching - Anthropic, Bedrock's
Anthropic models, OpenRouter's Anthropic and Gemini models, OpenAI from GPT-5.6 -
and changes nothing on one that caches by itself, such as Google. Bedrock's other
models, Nova among them, refuse a cache point inside a message, so for them only
the instructions and tools are cached. This holds even when the profile, or a
fallback profile, asks for full caching; the other profiles in the same chain
keep theirs. Explicit `cache: false` remains off; a conflicting
`bedrock_cache_messages` setting is disabled.

A profile turns it off with `cache: false`, or caches only the instructions and
tools with `cache: {"messages": false}`. Other provider-specific flags a profile
already sets, such as `anthropic_cache_messages`, still win for that profile.

A **Custom (Anthropic-compatible)** endpoint caches the conversation with a
breakpoint on the last message rather than Anthropic's automatic, top-level one. A
gateway such as 9router replaces every breakpoint on the system prompt, tools and
messages with four of its own but forwards the top-level one, and Anthropic
refuses a request with five.

Daily briefing, suggestions and memory maintenance expose these defaults in the
organization's model picker, together with reasoning effort. Changes are saved
explicitly to the shared model profile and affect every consumer of that profile.
Unset controls send no override; leave unsupported parameters at provider defaults.
Agents can override reasoning through the
[`thinking` capability](reference/capabilities.md#thinking), which uses Pydantic AI's
provider-neutral setting. Background roles have no agent spec and use the profile's
`thinking` default directly.

### Responses or Chat Completions

OpenAI publishes two APIs for the same models, and a profile on `openai`,
`azure`, `stav` or `xindu` stores which one its requests go to: `responses` or `chat`. A
`google` profile chooses between standard generation and
[the Interactions API](#googles-interactions-api). Every other provider serves one
API and stores nothing here.

Neither is right everywhere. OpenAI's newest models are served on Responses only
and answer Chat Completions with a 400, while most OpenAI-compatible servers -
vLLM, LM Studio, a LiteLLM proxy - implement only Chat Completions. So the
choice is a field on the profile, under **Agents → add a model → API**, and the
form starts on the default:

| Profile | Default |
|---|---|
| `openai`, no endpoint (OpenAI's own API) | `responses` |
| `openai` with an endpoint | `chat` |
| `xindu` | `responses` by default, `chat` with a custom endpoint |
| `azure` | `chat`, because the Responses API needs a recent `api_version` and the secret may pin an older one |
| `stav` | from the model: `chat` where it is served, else `responses` |

The default is only where the form starts. A regional OpenAI endpoint such as
`https://eu.api.openai.com/v1` is an endpoint that serves Responses, so pick it
there. An omitted choice is stored as its default, so changing the default
later does not move an existing profile.

**A Responses profile does not keep conversations with OpenAI.** The Responses
API stores each response on OpenAI's side unless told not to, while Chat
Completions stores nothing by default, so a Responses model sends
`store: false`. Reasoning is carried between turns as encrypted content rather
than by a stored response id, so nothing needs the stored copy. A profile that
wants it sets `openai_store` to `true` in its settings.

### Google's Interactions API { #googles-interactions-api }

A `google` profile sends its requests to Gemini's standard generation API unless it
chooses `interactions` under **Agents → add a model → API**. That builds Pydantic
AI's `GoogleInteractionsModel` on the same key. It is opt-in: an existing profile
and a new one that chooses nothing stay on `chat`.

AgenticOS sends the full conversation, including signed thinking, with
`store: false` on each Interactions request. It replays the history when
you switch APIs and does not rely on a previous interaction ID. This setting
describes the request. Check the provider's data policy for retention terms.

| | Standard generation (`chat`) | Interactions (`interactions`) |
|---|---|---|
| Interaction storage parameter | Not applicable | `store: false` |
| Continuation | The whole history each request | The whole history each request, signed thinking included |
| Native tools | Web search, web fetch, code execution, file search, image generation, computer use | The same without computer use, plus remote MCP servers |
| Settings it ignores, with a warning | `extra_body`, `logit_bias`, `parallel_tool_calls` | `top_k`, `presence_penalty`, `frequency_penalty`, `logit_bias`, `parallel_tool_calls`, `max_retries` |
| Cost and budgets | Priced by model | The same: priced by model and provider |

Google Vertex AI (`google_cloud`) profiles do not offer it yet. A test holds the
table to the installed Pydantic AI, so a framework update that changes a row fails
until this page is changed too.

### Where a Stav profile's requests run

A profile on `stav` stores a region: `eu`, `eea` or `global`. Stav answers only
from endpoints that compute in that region, fails over only inside it, and
refuses a request it cannot serve there. `global` sets no limit of its own. The region only narrows what the Stav
workspace's own policy allows.

Set it under **Agents → add a model → Region**. The form starts on `eu`, and an
omitted region is stored as `eu`, so a profile never leaves the EU unless it was
saved with `eea` or `global`.

The integration uses Pydantic AI's `StavProvider`, which gives each model its creator's profile
(schema rules, reasoning tags, which OpenAI-only features apply) rather than OpenAI's.

The region is sent as the `X-Stav-Runs-In` header on every request, not in the
body, so an `extra_body` in the profile's settings cannot replace it.

The model list in the form is asked with the same header, so it offers only the
models a run in the chosen region may use, and changing the region lists again.
`global` lists every model the key can reach.

Custom Stav catalogs use the vault key selected in the form. The caller must be able to see that key; the application never chooses a hidden organization key for a custom URL. Authenticated catalog caches are separated by credential. Request-level `extra_headers` cannot override the profile's EU or EEA restriction.

### Otari gateway

Select **Otari** when adding a model, save an Otari API key in the vault and select it for the profile. **Endpoint** is required: enter `https://api.otari.ai/api/v1` for hosted Otari. For an Otari EU account, set `https://eu.api.otari.ai/api/v1`; for a self-hosted gateway, use its API root ending in `/api/v1`, reachable from the API and workers.

Click **Load models** after choosing the endpoint and key. Editing either requires confirming the destination again; typing an address never sends the key.

Model suggestions come from that gateway's authenticated `/models` endpoint using the selected key. A custom endpoint requires `models:manage` and access to that key. Catalog caches are separated by endpoint and credential; a failed custom listing never substitutes the hosted catalog. The model field also accepts a model selector such as `anthropic:claude-sonnet-4-6`, or an alias/routing policy configured in Otari.

The integration uses Pydantic AI's built-in `OtariProvider` with its Chat Completions model. A `provider:model` selector such as `anthropic:claude-sonnet-4-6` gets that vendor's model-family profile. A routing alias or a selector that names a multi-vendor host without identifying the model family uses the Chat Completions defaults. The gateway still receives the same model ID. Check advanced options such as reasoning effort when you upgrade a profile with one of these selectors.

Requests always use Chat Completions; the form does not offer Responses or Stav's region controls. Keys and endpoints are passed explicitly from the profile, without an `OTARI_*` or `OPENAI_API_KEY` environment fallback. Otari's gateway budgets and routing are additional controls; AgenticOS still applies its own budgets and approvals.

Direct `provider:model` selectors use the upstream model's bundled catalog price for AgenticOS budgets; bare routing aliases and unknown models remain explicitly partially priced. These are upstream price estimates: use Otari's usage view for gateway charges.

## Providers

Chat providers supported by Pydantic AI, Stav with its regional routing among them, plus Otari through its built-in provider and MiniMax through its compatible API.

Standard providers use Pydantic AI's model and provider inference. The platform records credential shapes and integrates provider packages where needed.

!!! info "What Custom URL means"

    The provider's SDK names an endpoint parameter, so you can point a profile at a
    gateway, a LiteLLM proxy or a model server on your own network instead of the
    vendor's public API.

    It is a field on the **profile**, not on the key. A key says what
    authenticates, an endpoint says where the request goes — so the same key can
    front a staging proxy and a production one as two profiles.

    A key is sent only to an endpoint it is stored for. Add the endpoint to the key
    in the vault, or add the key from this form, which stores it for the endpoint
    typed here ([Where a key may be sent](secrets.md#where-a-key-may-be-sent)).

    Set it under **Agents → add a model → Endpoint**, which appears only for the
    providers marked below. Storing one for a provider that has none is refused,
    rather than accepted and dropped.

### Hosted

| Provider | id | Credential | Custom URL |
|---|---|---|---|
| OpenAI | `openai` | API key, or none | ✓ |
| Anthropic | `anthropic` | API key | ✓ |
| Google Gemini | `google` | API key | ✓ |
| TypeSafe (Jev) | `typesafe` | API key | ✓ |
| OpenRouter | `openrouter` | API key |  ✓ |
| Otari | `otari` | API key | ✓ |
| Alibaba Cloud | `alibaba` | API key | ✓ |
| Cerebras | `cerebras` | API key | |
| DeepSeek | `deepseek` | API key | |
| Fireworks AI | `fireworks` | API key | |
| GitHub Models | `github` | API key | |
| GitHub Copilot | `github_copilot` | account token / personal sign-in | |
| Groq | `groq` | API key | |
| Heroku AI | `heroku` | API key | ✓ |
| LLMTR | `llmtr` | API key | |
| MartLLM | `martllm` | API key | ✓ |
| Requesty | `requesty` | API key | ✓ |
| Atlara | `atlara` | API key | ✓ |
| Straitly | `straitly` | API key | ✓ |
| bf16.ai | `bf16` | API key | ✓ |
| WorldRouter | `worldrouter` | API key | ✓ |
| Cheaper Inference | `cheaper_inference` | API key | ✓ |
| Hopscotch | `hopscotch` | API key | ✓ |
| Voight | `voight` | API key | ✓ |
| Nodecode | `nodecode` | API key | ✓ |
| TrustedRouter | `trustedrouter` | API key | ✓ |
| Xindu | `xindu` | API key | ✓ |
| AI API (aiapi.network) | `aiapi_network` | API key | ✓ |
| QuickSilver Pro | `quicksilverpro` | API key | ✓ |
| Mistral | `mistral` | API key | |
| MiniMax | `minimax` | API key | ✓ |
| Kimi Code (plan) | `kimi_code` | API key | ✓ |
| Alibaba Coding Plan | `alibaba_coding_plan` | API key | ✓ |
| OpenCode Go | `opencode_go` | API key | ✓ |
| Ollama Cloud | `ollama_cloud` | API key | ✓ |
| Nous Portal | `nous_portal` | API key | ✓ |
| Inception | `inception` | API key | ✓ |
| Cline | `cline` | API key | ✓ |
| Chutes | `chutes` | API key | ✓ |
| Synthetic | `synthetic` | API key | ✓ |
| CLIProxyAPI (subscription gateway) | `cliproxyapi` | API key | ✓ |
| Moonshot AI | `moonshotai` | API key | |
| Nebius AI Studio | `nebius` | API key | |
| OVHcloud AI Endpoints | `ovhcloud` | API key | |
| SambaNova | `sambanova` | API key | ✓ |
| Stav.ai | `stav` | API key | ✓ |
| Together AI | `together` | API key | |
| Vercel AI Gateway | `vercel` | API key | |
| Z.AI | `zai` | API key | ✓ |
| xAI (Grok) | `xai` | API key | ✓ (`api_host`) |
| Cohere | `cohere` | API key | |
| Hugging Face | `huggingface` | API key | ✓ |

LLMTR lists only models advertising `CHAT_COMPLETIONS`. A model without a reviewed price in the bundled snapshot can run only without an active dollar ceiling; its cost remains marked incomplete. A budgeted run also refuses further LLMTR calls when earlier usage has an unknown cost.

Select **MiniMax** for its OpenAI-compatible Chat Completions API. Store your M Plan API key as a MiniMax vault key; a metered API key uses its own billing instead. An empty Endpoint uses `https://api.minimax.io/v1`; set a custom Endpoint only for the region or gateway your key belongs to. Enter the exact model ID from your account, for example `MiniMax-M3.1-Flash`; this integration does not enumerate a plan-specific catalog. MiniMax history has its own provider identity, so OpenAI encrypted reasoning is not sent to it. Token prices, when known, are budget estimates rather than your subscription bill.

For a **Z.AI GLM Coding Plan**, select **Z.AI** and explicitly set **Endpoint** to `https://api.z.ai/api/coding/paas/v4` (global) or `https://open.bigmodel.cn/api/coding/paas/v4` (China), using a key for that plan and region. Leaving Endpoint empty keeps the ordinary metered API; existing profiles do not change.

**Subscription plan keys.** Four more providers bill a subscription plan through a plan key for an OpenAI-compatible endpoint. Store the plan's key under the matching vault purpose; the model list comes from that key's own catalog, and an empty Endpoint uses the plan's default.

| Provider | Default endpoint | Other region or note |
|---|---|---|
| Kimi Code (plan) | `https://api.kimi.ai/coding/v1` | China: `https://api.kimi.com/coding/v1` |
| Alibaba Coding Plan | `https://coding-intl.dashscope.aliyuncs.com/v1` | China: `https://coding.dashscope.aliyuncs.com/v1` |
| OpenCode Go | `https://opencode.ai/inference/go/openai/v1` | Models not served over this protocol are refused by the endpoint |
| Ollama Cloud | `https://ollama.com/v1` | Cloud models of your Ollama account |

A plan key is not interchangeable with the vendor's metered API key. Some vendors restrict plan keys to coding tools; using one from an agent platform is your decision and may limit or suspend the plan. AgenticOS budgets treat this usage as unpriced subscription use.

**OpenCode Go sessions.** AgenticOS sends `x-opencode-session` and its own `agenticos/<version>` user agent on Go model requests. A published agent uses its stable agent ID within the conversation, so renaming it does not change the session. Inline and dynamic specialists use separate parent-and-name scopes; reviewers have their own scope. Without a conversation the run ID is used; models built outside a run keep one generated session across their fallback chain. Explicit `extra_headers` still override either header.

OpenCode Go is intended for typical coding-agent traffic. These routing headers do not change the subscription's permitted use; configuring a Go profile does not make it unrestricted general-purpose inference.

**More OpenAI-compatible accounts.** Nous Portal, Inception, Cline, MartLLM, Requesty, Atlara, Straitly, bf16.ai, Cheaper Inference, Hopscotch, Voight, Nodecode, TrustedRouter, Xindu, AI API (aiapi.network), QuickSilver Pro, Chutes and Synthetic take the key from that service's own console. An empty Endpoint uses its default below. Nous Portal, Chutes and Synthetic subscriptions are unpriced. AgenticOS prices Cline credits and Inception usage where it knows the model's price.

| Provider | Default endpoint |
|---|---|
| Nous Portal | `https://inference-api.nousresearch.com/v1` |
| Inception | `https://api.inceptionlabs.ai/v1` |
| Cline | `https://api.cline.bot/api/v1` |
| MartLLM | `https://api.martllm.com/v1` |
| Requesty | `https://router.requesty.ai/v1` |
| Atlara | `https://api.atlara.ai/v1` |
| Straitly | `https://api.straitly.ai/v1` |
| bf16.ai | `https://api.bf16.ai/v1` |
| WorldRouter | `https://inference-api.worldrouter.ai/v1` |
| Cheaper Inference | `https://api.cheaperinference.com/v1` |
| Hopscotch | `https://api.hopscotchlabs.ai/v1` |
| Voight | `https://gateway.voight.xyz/v1` |
| Nodecode | `https://api.nodecode.ai/v1` |
| TrustedRouter | `https://api.trustedrouter.com/v1` |
| Xindu | `https://xindu.xyz/v1` |
| AI API (aiapi.network) | `https://api.aiapi.network/v1` |
| QuickSilver Pro | `https://api.quicksilverpro.io/v1` |
| Chutes | `https://llm.chutes.ai/v1` |
| Synthetic | `https://api.synthetic.new/openai/v1` |

**WorldRouter.** Use your [WorldRouter](https://www.worldrouter.ai) API key in a
vault profile. The model picker reads the authenticated catalog and preserves
model IDs, including routing suffixes. Context lengths and prices are not inferred
from model names. Set custom token prices on the profile for runs with a dollar
limit; without those prices, uncapped runs remain available and costs stay unpriced.

**Requesty in the EU.** Set the Endpoint to `https://router.eu.requesty.ai/v1` to keep Requesty's processing in the EU; inference stays there only with an EU model id (ending in `@eu`).

**Requesty pricing.** Requesty can charge a markup over its upstream provider. Set custom token prices on the profile to use it with a dollar limit. Without those prices, uncapped runs remain available and their Requesty costs are unpriced. See [Requesty pricing](https://www.requesty.ai/pricing).

**Atlara pricing.** Atlara can charge a different rate from the model maker, and its model list carries no prices. Set custom token prices on the profile to use it with a dollar limit. Without those prices, uncapped runs remain available and their Atlara costs are unpriced. See [Atlara models](https://atlara.ai/models).

**Straitly pricing.** Straitly bills its own per-token rates, which can differ from the model maker's. Set custom token prices on the profile to use it with a dollar limit. Without those prices, uncapped runs remain available and their Straitly costs are unpriced. See [Straitly pricing](https://straitly.ai/pricing).

**bf16.ai pricing.** bf16.ai bills its own per-token rates, which can differ from the model maker's, and routing aliases such as `bf16/auto` select a model per request. Set custom token prices on the profile to use it with a dollar limit. Without those prices, uncapped runs remain available and their bf16.ai costs are unpriced. See [bf16.ai pricing](https://bf16.ai/pricing) and [bf16.ai docs](https://bf16.ai/docs).

**Cheaper Inference pricing.** The picker lists models that support Chat Completions. [Rates](https://api.cheaperinference.com/public/models) can vary by route. Set input and output token prices on the profile to use a dollar limit. Without those prices, runs without a limit are still available and show no cost estimate.

**Hopscotch pricing.** The picker lists the Hopscotch models that serve Chat Completions; embedding models are left out of it. The same filter applies to a custom endpoint: each model it lists needs `chat_completions` in `uniblock.endpoint_families`, so a proxy that returns model ids without that field shows an empty picker even when chat requests work. Model ids are pinned as `provider/model`, for example `z-ai/glm-5.3`. Set custom token prices on the profile to use it with a dollar limit. Without those prices, uncapped runs remain available and their Hopscotch costs are unpriced. See the [Hopscotch documentation](https://docs.hopscotchlabs.ai/integrations/overview).

**Voight pricing.** Voight bills its own per-token rates, which can differ from the model maker's. Model ids are `vendor/model`, for example `qwen/qwen3.8-27b`. Set custom token prices on the profile to use it with a dollar limit. Without those prices, uncapped runs remain available and their Voight costs are unpriced. See the [Voight models and prices](https://voight.xyz/models) and the [Voight documentation](https://docs.voight.xyz/gateway/quickstart).

**Nodecode.** Save a [Nodecode](https://nodecode.ai/docs/cyber) API key in the vault and choose
`nodecode-cyber-v1`. The picker reads the public catalog without the key and
shows only Cyber v1, not the classifier or image model. Set custom token prices
on the profile before running with a dollar budget.

**TrustedRouter.** [TrustedRouter](https://trustedrouter.com) routes to models from many providers. Store a key from its [console](https://trustedrouter.com/console/api-keys). The picker reads its public model list, so it fills before a key is stored, and an Endpoint of your own is asked for that list without the key. Requests carry `X-Title: AgenticOS`, so TrustedRouter can see where the usage comes from; an `X-Title` in the profile's `extra_headers` replaces it. Rates differ by model and route. Set custom token prices on the profile to use it with a dollar limit. Without those prices, uncapped runs remain available and their TrustedRouter costs are unpriced. See the [TrustedRouter documentation](https://trustedrouter.com/docs).

**Xindu.** [Get API Key](https://xindu.xyz) and save the key in the vault under **Xindu**. Select it to list the models available to that key. Leave **Endpoint** empty for Responses or choose Chat Completions in the **API** field. Set token prices on the profile to use a dollar limit. Without prices, uncapped runs remain available and their cost is unpriced.

**AI API (aiapi.network).** Create a key at [aiapi.network/keys](https://aiapi.network/keys) and save it in the vault under **AI API (aiapi.network)**. The picker lists the text models that key can use; image, video, audio and embedding models are left out of it. The same filter applies to a custom endpoint: each model it lists needs `"type": "text"`, so a proxy that returns model ids without that field shows an empty picker even when chat requests work. AI API bills its own per-token rates, which can differ from the model maker's. Set custom token prices on the profile to use it with a dollar limit. Without those prices, uncapped runs remain available and their AI API costs are unpriced. See the [AI API documentation](https://docs.aiapi.network).

**QuickSilver Pro.** Create a key at [quicksilverpro.io/dashboard](https://quicksilverpro.io/dashboard/?utm_source=agenticos) and save it in the vault under **QuickSilver Pro**. The picker lists the chat models that key can use: it keeps only entries whose `supported_apis` include `chat.completions`. The same filter applies to a custom endpoint, so a proxy that returns model ids without that field shows an empty picker even when chat requests work. QuickSilver Pro bills its own per-token rates, which can differ from the model maker's. Set custom token prices on the profile to use it with a dollar limit. Without those prices, uncapped runs remain available and their QuickSilver Pro costs are unpriced. See the [QuickSilver Pro documentation](https://quicksilverpro.io/docs/?utm_source=agenticos).

**MartLLM pricing.** Marketplace rates vary by route. AgenticOS does not infer a bill from a model maker’s snapshot or the catalog’s rolling average. Set custom token prices on the profile for runs with a dollar ceiling; without them, uncapped runs remain available and costs stay unpriced. Custom rates are your accounting policy, not a verified marketplace charge. See [MartLLM billing and price limits](https://martllm.com/docs/pricing).

**Your own CLIProxyAPI gateway.** Accounts whose vendors offer no plan key (Antigravity, Grok Build, Devin, Muse Code, Kimi Code sign-in and others) can also be used through a [CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI) gateway that you or your operator run outside the stack. [Subscription accounts](#subscription-accounts) are the same idea built in, with each person's accounts kept apart. Sign the accounts in to the gateway with its own login commands, add a client key under `access.api-keys`, then create a **CLIProxyAPI (subscription gateway)** profile with its Endpoint (for example `http://cliproxyapi:8317/v1` for a gateway container on the deployment's network) and that client key. Every account the gateway holds is available to whoever can use the profile, so run a personal gateway for a personal account. Add the gateway's host to `OUTBOUND_PRIVATE_ALLOWLIST`; loopback addresses are never reachable from the server. Vendors may limit or suspend accounts used this way; that risk is the account owner's.

Choose the vault key and confirm the destination before loading models. A custom catalog uses that key and endpoint only; an unavailable listing leaves the model field editable rather than substituting the general API catalog. AgenticOS budget estimates do not measure your remaining subscription allowance.

### Subscription accounts { #subscription-accounts }

If the deployment has no subscription gateway configured, **Settings → Subscriptions** explains that subscriptions are not enabled instead of showing a blank page. **Retry** refreshes availability after an administrator configures the gateway; it does not start a provider sign-in. Failed reads show an error with a retry action.

In the agent editor and chat model picker, start with **Your subscriptions**, choose a familiar provider such as **Claude Code (Pro, Max)** or **ChatGPT (Codex)**, then **Connect**. Sign-in opens in place and returns to the model picker; the list comes from that vendor's connected accounts, not a guess based on model names. Unavailable accounts offer **Reconnect**. You can still manage and disconnect accounts under **Settings → Subscriptions**. Organization API keys are a separate group; manually configured gateways and endpoints are under **Advanced / custom endpoint**. Existing `subscription_accounts` and `cliproxyapi` profiles keep their API IDs.

Chat catalogs show every chat-capable entry rather than silently stopping at 100. The picker shows the number of choices, whether the catalog is live or a limited fallback, and a refresh action. OpenRouter shows its current catalog region; changing it is explicit and preserves that region when saving the new model. Saved models keep their own connection settings.

In the setup conversation, the application administrator can answer the AI question with **My subscription** and sign in with a Claude or ChatGPT plan they already pay for. It is optional, it is hidden when the deployment has no subscription gateway, and the account remains personal: it does not configure the organization’s shared starter model. A member’s start has no subscription step; members connect their own accounts under **Settings → Subscriptions**.

With `models:manage`, you can use the built-in AgenticOS in a new organization by choosing your own chat model. This uses shipped defaults and leaves shared model settings and unpublished Builder edits unchanged. Without that permission the picker shows the model in use and says that somebody who can manage the organization’s models can change it. Without a chat model or an organization model, the setup card remains, and tells somebody who may not connect a model that an administrator connects one for the team. Other agents still require publication before normal chat.

When several personal accounts are connected, open the **Account** tab and choose the account, just as you choose a stored API key. Subscription models use the same searchable list as API providers; selecting a model applies it immediately. Applying a model binds it to that account using an opaque route; it does not silently switch to another account. Account-specific profiles require the caller to have that account connected. The picker restores the account and model when reopened, and keeps account routing out of display names.

**Settings → Subscriptions** lists each connected account separately, with quota windows, remaining percentages, progress bars and reset times. The model picker’s **Account** tab uses the same view for every account of the selected provider.

Claude, Codex, Antigravity and both Kimi Code regions read quota metadata without making an inference request. Claude includes five-hour, weekly and model-family windows. Antigravity preserves separate model groups; Kimi preserves weekly and rolling windows. Devin shows reported daily and weekly snapshots. Grok and Meta allowance reads are not available through this gateway connection.

Usage refreshes every minute while visible, or every five minutes for Claude, and can be refreshed manually. Older observations are marked stale. Failed reads remain explicit; missing quota data never becomes a full allowance. Kimi Code (kimi.com) and Kimi Code (kimi.ai) are separate regional sign-ins; neither entry represents a consumer-chat plan.

All connection groups are visible immediately. Connected subscriptions show a status badge and account identity; adding another account is a secondary action. Reopening the picker restores the subscription source and model from the saved subscription profile.

Subscription models use the AgenticOS instructions and tools in the Pydantic AI runtime. They do not launch Claude Code or another coding harness. In Capabilities, **Delegate to agents** groups subagents, **Claude Code & Codex** and **Other installed agents**. Coding Agent remains enabled in the default AgenticOS template. Groups follow everyday work, knowledge, research, outputs, delegation, automation and channels, with advanced tuning collapsed last. Enabled capabilities appear first within each group, followed by recommended ones.

People sign in to their own subscriptions from the console, and models on the
**Subscription accounts** provider run on them. Under **Settings → Subscriptions**, each person connects Claude (Pro, Max), ChatGPT (Codex),
Google Antigravity, Grok, Kimi, Devin or Meta AI accounts. A sign-in shows a code
to enter on the provider's page, or asks for the address the browser ended on
after approving.

A profile on this provider takes only a model id, with no key and no endpoint.
**Add model** lists the models your own accounts serve. When a person chats with
an agent on such a profile, the run uses that person's accounts and nobody
else's. A run started by an API key, a published agent's visitor or background
work has no person behind it, so it is refused. For the same reason the platform
never picks such a model for a new agent.

The `subscription-gateway` service ships with the stack and runs
[CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI) (MIT) once per person
per organization. It starts a person's process on first use and stops it after
ten idle minutes. Each process listens on loopback with its own keys and
sign-in directory, and the API derives which one a request reaches from the
organization and the person; a browser never names it. When a member leaves, a
background job deletes their sign-ins; deleting an organization deletes every
member's. Signing in to the same account in two organizations means signing in
twice.

Scopes also include the membership ID: rejoining creates a new scope, so
an old cleanup job cannot delete newly connected accounts. Credential deletion is
queued even while the gateway is disabled; a disabled or failing gateway leaves a
visible failed job rather than confirming deletion. Retry that job after restoring
the gateway. A failed sign-in status read shows an error and a Retry control.

Vendors may limit how a subscription is used outside their own apps and can
suspend an account for it. The console states this risk, and the account owner
accepts it. Cursor and Qwen Code have no sign-in the gateway supports, so they
are not offered. AgenticOS budgets record these runs without a price, because a
subscription's remaining allowance is not measured per token. See
[configuration](configuration.md#subscription-accounts) for running the gateway.

### Self-hosted

| Provider | id | Credential | Custom URL |
|---|---|---|---|
| System One API | `system-one` | API key, or none | ✓ |
| Ollama | `ollama` | none | required |
| LiteLLM proxy | `litellm` | none | required (`api_base`) |

These two are why "no credential" is a stored **kind** rather than an empty string.
A model server on your own network usually has nothing to authenticate against, and
the vault refuses an empty secret — so the resolver switches on a total set instead
of treating a missing value as a special case.

**A keyless profile needs its endpoint, and that is the only thing it needs.** The
key field goes optional as soon as one is filled in. Without an endpoint the
profile is refused: there is no public API to fall back on and nothing to
authenticate with. The add model form therefore asks Ollama and a LiteLLM proxy
for the endpoint, with a local example. It asks Ollama for no key; a LiteLLM
proxy that checks a master key can be given one, as an option.

!!! note "The endpoint is what marks a profile self-hosted, not `keyless`"

    `keyless` is true of `openai` as well. OpenAI-compatible servers (vLLM, LM
    Studio, a LiteLLM proxy) speak its Chat Completions API, which is why an
    `openai` profile with an endpoint defaults to it - see
    [Responses or Chat Completions](#responses-or-chat-completions).

    So "no key" alone does not distinguish a deliberate local model from a profile
    whose key was deleted — and the secret foreign key is `ON DELETE SET NULL`,
    which makes the second case ordinary. A run resolves a keyless profile only
    when it carries an endpoint; otherwise it is refused with the same "no key
    configured" message it always had.

### Your own endpoint

| Provider | id | Credential | Custom URL |
|---|---|---|---|
| Custom (OpenAI-compatible) | `openai_compatible` | API key | ✓ |
| Custom (Anthropic-compatible) | `anthropic_compatible` | API key | ✓ |

These two are an API *shape* rather than a vendor. You type the address of a
server you run or a gateway you trust, and the key that authenticates it. Pick
the one that matches what your endpoint answers:

| Your endpoint answers | Choose | The address to enter |
|---|---|---|
| `POST /chat/completions` — vLLM, LM Studio, a LiteLLM proxy, most gateways | `openai_compatible` | the `/v1` root, such as `https://llm.example/v1` |
| `POST /v1/messages` — Anthropic's own API shape | `anthropic_compatible` | the API root, such as `https://llm.example` |

Both need an endpoint and a key. There is no public API to fall back on, so a
profile without one is refused rather than sent somewhere else.

The key is stored in the vault under the provider's own name, which says there
that it authenticates *that* endpoint rather than a vendor's public API. That is
why they are entries of their own rather than an `openai` or an `anthropic`
profile with an endpoint: a key filed under a vendor names that vendor.

!!! info "The Anthropic address carries no `/v1`"

    Anthropic's SDK posts to `<endpoint>/v1/messages`, so the endpoint is the
    API root. An address that already ends in `/v1` is trimmed for you, so
    either spelling works — but the root is what the platform asks for.

**Load models** reads the list from the same endpoint, with the same key, so
the dropdown offers what your server actually serves. The model id stays free
text: a server that publishes no list can still be used by typing the id.

**Tool call ids are kept per response.** Some servers number the tool calls in
every response from `call_0`, so two different calls carry the same id. A
`openai_compatible` profile stores each id with a short suffix from the response
it came in, such as `call_0_k3ZcR9aQ`, and sends your server the id it wrote.
Approvals, drawings and the transcript use the stored id. Other providers keep
the platform's own guard: a reused id is renamed `call_0_r2`, and that name is
what the provider is sent back.

**Anthropic and Bedrock get ids they accept.** Their APIs refuse a tool call id
with any character but letters, digits, `_` and `-`, and Bedrock one longer
than 64 characters. A history that reaches them from another provider, through a
fallback or a parked run resumed on another profile, can hold such an id, such as
`functions.lookup:0` or the `call_0~2` older renames produced. Each request to
them carries a copy with those ids replaced by a readable prefix and a short
digest, the same for a call and its results. The stored history keeps the
original id, and a history whose ids already fit is sent unchanged.

**Embeddings through the same gateway.** A gateway reached by a `openai_compatible` chat profile can
embed too: register it under Knowledge → Integrations as a **service connection** with API style
*OpenAI-compatible* and choose the same vault key (its purpose is `openai_compatible`). The collection
then uses the **Custom (OpenAI-compatible)** embedding provider with a model you type, after a Test
against its stored chunks. See [File processing](file-processing.md#a-custom-openai-compatible-endpoint-and-the-test).

### Tell a gateway who each request is for { #member-assertions }

An `openai_compatible` profile sends every request with the same key, so the
gateway behind it sees one caller however many people run agents through it. It
cannot count, limit or log usage per person. A profile that asserts its members
adds a header to each request: a short-lived JWT, signed with a key the
organization shares with its gateway, naming the member the run is for. Ten
people running agents at the same time on one profile send ten different
assertions, each with its own person.

It is off until a profile opts in, and only a `openai_compatible` profile can:
a vendor's public API is never told who the members are.

**Set it up.**

1. Generate a key of at least 32 characters, such as `openssl rand -base64 48`,
   and give it to your gateway.
2. In the vault, add it with the purpose **Model gateway member assertions**
   (`model_member_assertion`, kind `member_assertion_key`), stored for the
   profile's endpoint, as you store the gateway's own key.
3. Set `member_assertion` on the profile through the API
   (`POST /api/v1/providers/model-profiles`, or
   `PATCH /api/v1/providers/model-profiles/{id}`):

```json
{
  "member_assertion": {
    "secret_id": "<the key's vault id>",
    "header": "X-AgenticOS-Member-Assertion",
    "issuer": "agenticos",
    "audience": null,
    "subject": "user_id",
    "include_email": false,
    "lifetime_seconds": 120,
    "when_no_member": "omit"
  }
}
```

Every field but `secret_id` has the default shown. `null` stops asserting.
`audience`, when set, names the gateway the tokens are for (see below). The
key is checked as the profile's own key is: it has to be this organization's,
visible to you, and stored for the endpoint. Moving the profile to another
endpoint checks it again. The key is never returned, and a profile whose key was
deleted, or is no longer stored for its endpoint, refuses its runs rather than
sending them unsigned.

`include_email` adds the member's verified address to each token. Leave it off
unless the gateway needs the address: `sub` is enough to count and limit, a
token is signed but not encrypted, and gateways often log request headers.

**What the assertion says.** A compact JWT, header `{"alg": "HS256", "typ":
"JWT"}`, signed fresh for every request, streamed or not:

| Claim | Value |
|---|---|
| `iss` | The profile's `issuer` |
| `aud` | Only when the profile sets `audience`: that value |
| `sub` | With `subject: user_id`, the member's id on this platform. With `subject: oidc_subject`, the `sub` the deployment's `OIDC_ISSUER` gave them |
| `idp` | Only with `oidc_subject`: `OIDC_ISSUER` without its trailing slash, the issuer that `sub` belongs to |
| `email` | Only when the profile sets `include_email`: the member's address, when it is verified |
| `org` | The organization's id |
| `run` | The run's id |
| `iat`, `exp` | Integers; `exp` is `iat` plus `lifetime_seconds`, 10 to 300 |

With `oidc_subject`, a member who did not sign in through that issuer, through
Google for instance, is asserted by no request. A profile whose own
`extra_headers` already send the assertion's header, in any case, is refused
when it is saved: the assertion would replace that value, a proxy's own
`x-api-key` for instance, on every request.

**Whose name a request carries.** The run's person: the member in the chat, a
linked channel account, a schedule's creator, a workflow run's principal. The
agent's fallbacks, its reviewers and judges, the completion check, the browser's
step model, every delegate and a call's text twin sign for the same person, each
with its own profile's key and header.

In a [room](console.md#rooms), that is the member who asked. Everyone in the
room reads the answer, but the run's history names the asker, and a request for
nobody would let a member get around a per-person limit by asking there. A run
started with an [API key](api.md#organization-api-keys) is for the member who
issued the key, whoever holds it: the gateway counts all the traffic of a key an
integration shares, and applies its limits, to that one person.

This differs from the [member identity](mcp.md#verify-member-identity) an MCP
server is sent in `X-AgenticOS-Identity`, which names nobody in a room, and
names a key's issuer only when the key has `mcp:personal:use`.

Some runs are for nobody: a channel account nobody linked, a public trigger or
form, a visitor to a widget. `when_no_member` decides what their requests carry.
`omit` sends no header and leaves the gateway to refuse or allow them.
`agent_owner` asserts the owner of the run's agent, when it has one.

A run an administrator starts while impersonating somebody asserts nobody,
whatever `when_no_member` says: neither the person, who did not ask, nor the
owner. A person who is no longer an active member of the organization is not
asserted either. The member is read once, on the run's first request. The
suggested next steps made after an answer follow the same terms as its run.

**Personal model keys.** A run on a person's own model key (personal model
credentials) carries the assertion as any other run does: the key pays, the
assertion names its owner, and a profile whose signing key is gone refuses
the run rather than send it unsigned.

**Background work.** Nightly suggestions, watches and memory maintenance each
make a run of their own, recorded for one member: their requests name that
member, under the same rules. An eval run and a table column fill are recorded
for the member they were started as, so one started while impersonating
somebody names that person.

**Copying the profile.** A profile copied with an
[exported agent](concepts.md#export-and-import) keeps its assertion settings.
Its signing key travels as a vault reference, never as its value, just as the
provider key does. On import, choose a key of the destination organization
with the purpose **Model gateway member assertions**, stored for the same
endpoint: the copy is checked as a new profile is. Skipping that key refuses
the copy rather than create one that names nobody.

**Not covered.** Reading pictures and scans while a document is ingested is
not a run and is done for nobody, so its requests carry no assertion, whatever
`when_no_member` says. A gateway that refuses requests without one refuses
those too: give **Read by a model** a profile that does not assert, or let the
gateway accept that profile's requests unsigned. A workflow's decision step
never reaches such a profile: it takes a decision profile, and no provider
that can assert serves decisions.

**Verify it at the gateway.** Check the gateway's own key first, then the
assertion. Pin HS256, the issuer, and the claims you rely on:

```python
# fmt: off
import jwt
KEY, ISSUER, ORG = "<the shared key>", "agenticos", "<your organization id>"
def member_of(headers):
    token = headers.get("X-AgenticOS-Member-Assertion")
    if token is None:
        return None  # A run for nobody: refuse it, or count it as shared.
    claims = jwt.decode(token, KEY, algorithms=["HS256"], issuer=ISSUER, leeway=30,
                        options={"require": ["iss", "sub", "org", "iat", "exp"]})
    if claims["org"] != ORG or claims["exp"] - claims["iat"] > 300:
        raise jwt.InvalidTokenError("Not one of this organization's members")
    return claims["sub"]  # With oidc_subject, also check claims["idp"].
```

An assertion lives for up to five minutes and travels beside the gateway's own
key; do not accept it on its own. The client may retry a request with the same
assertion, so it carries no `jti` to refuse a repeat with.

Give each gateway a signing key of its own. A key stored for two endpoints signs
tokens that both gateways accept until they expire. Where a key has to be
shared, set `audience` on each profile and have each gateway pass its own to
`jwt.decode(..., audience=...)`; set both at once, since PyJWT refuses a token
whose `aud` it was not told to expect.

### When the credential is not an API key

| Provider | id | Credential |
|---|---|---|
| Azure OpenAI | `azure` | key **+** endpoint **+** pinned API version |
| AWS Bedrock | `bedrock` | access key id, secret key, region, optional session token |
| Google Vertex AI | `google_cloud` | service account JSON |
| ChatGPT (Codex subscription) | `openai_codex` | a ChatGPT sign-in, stored by signing in rather than typed |
| ChatGPT (official plan usage) | `openai_chatgpt` | an application grant with separate plan consent, created by signing in |
| Subscription accounts | `subscription_accounts` | each person's own subscription sign-ins, through the bundled gateway; no key |

The first three are the reason a secret has a *kind* at all. A form that collected one
opaque token for Azure would collect something fillable-in-correctly that still
fails at the first run. See [secret kinds](secrets.md#kinds).

!!! note "Two ids are rewritten on the way to the SDK"

    An `openai` profile is built as `openai-chat` or `openai-responses`, and an
    `azure` one as `azure` or `azure-responses`, by the API it stores, rather than
    taking the Responses API that plain `openai` infers. See
    [Responses or Chat Completions](#responses-or-chat-completions).

    `google_cloud` is built as `google-cloud`. Neither changes what you store.

### Running on a ChatGPT subscription

`openai_codex` runs OpenAI models on the Codex backend through a ChatGPT
subscription, rather than through a metered API key. It is meant for **personal
use**: the sign-in is one person's subscription, and every run on a profile that
uses it counts against that person's ChatGPT limits.

Nobody can type the credential. You sign in with ChatGPT instead, by default
with a short code:

1. Under **Vault → add a secret** (or **Agents → add a model**, with **ChatGPT
   (Codex subscription)** selected, or **Settings → Coding accounts**), choose
   **Sign in with a code**. ChatGPT's device page opens in a new tab and the form
   shows a code.
2. Enter the code on that page and approve the sign-in. The form notices the
   approval by itself and finishes; nothing is pasted back.

The code works for 15 minutes, only for the person who started the sign-in.
If your account cannot use device codes, open **Paste an address instead**:
choose **Sign in with ChatGPT**, approve it, and copy the address ChatGPT sends
the browser to (`http://localhost:1455/...`, which does not load) back into the
form. That address also works once, only for the person who started the
sign-in, and only within 15 minutes.

The access token expires and is refreshed while models run. Each refresh spends
the refresh token, so the new pair is sealed back into the same vault secret
straight away. Two runs refreshing at the same moment can still race. The one
that loses is refused, and the fix is **Reconnect** on the secret, which signs in
again without changing its id.

!!! warning "What a ChatGPT sign-in is not"

    - **It is not the Codex CLI's `auth.json`.** That file holds the CLI's own
      grant. Refresh tokens are single-use, so whichever of the two refreshed
      first would sign the other out.
    - **Check the Vault audience before sharing.** Only an `openai_codex`
      secret with organization visibility and no individual owner allows an
      organization model to spend the subscription in open channels, API and
      MCP runs, public runs and background jobs. This also applies to fallbacks.
      Review existing shared secrets before upgrading. Keep personal sign-ins private.
    - **Publishing checks every model.** Private and team sign-ins require a
      signed-in person who can view the secret. An API key cannot borrow its
      issuer's grant. The same check applies to rollbacks, promotion, reviewers,
      specialists, capabilities, pinned delegates and the first three fallbacks.
      Coding agents still check personal access before passing credentials to Codex.
    - **It is not offered to a specialist the model invents.** Under
      [`allow_dynamic`](reference/capabilities.md#delegation) a run's model may
      pick a specialist's model from the organization's profiles. A profile on a
      sign-in, or one whose first three fallbacks reach one, is on that list only
      when the agent's spec names that exact profile as one of the models above.
    - **The spend shown is not your bill.** A run is priced at the OpenAI API
      rates for the same model, which is what a [budget](governance.md#budgets)
      can reason about. The subscription itself is billed by OpenAI at a flat rate.
    - **Some settings are ignored.** The Codex backend drops `max_tokens`,
      `temperature` and `top_p`.

### Deliberately absent

Four names Pydantic AI knows are not here. `sentence-transformers` and `voyageai`
are embedding models, `bedrock-mantle` is not a chat provider a profile can point
at, and `gateway` does not resolve to a provider class — it is a routing prefix
over the others.

`tests/test_model_profiles.py` constructs every entry in the catalog, so a provider
cannot be selectable in the Builder without being constructible at run time.

## Which list answers which question

Six things in this repository know something about models and providers, and they
are **not** six copies of one list. Each answers a different question, and the one
they are all derived from is the first:

| Ask | Answered by |
|---|---|
| Which providers may a profile point at, and what credential does each want? | `PROVIDERS` in `backend/app/agents/model_resolver.py` — **the source of truth**, and only for the part model inference cannot know |
| How do I construct the client? | `pydantic_ai`'s own `infer_provider_class` / `infer_model`. Not this platform's business, and deliberately not restated here |
| How do I read this provider's live model list? | `backend/app/core/catalog/model_listings.json` |
| What do I suggest when the provider cannot be asked? | `backend/app/core/catalog/curated_models.json` |
| What does this model cost, and how much context does it take? | the `genai-prices` snapshot, through `model_catalog.priced_model` |
| Which models draw images? | `backend/app/core/catalog/image_models.json`, plus the SDK's own answer about which providers can draw at all |

!!! info "Everything below the first row is derived from it"

    A derived copy that drifts fails nothing at run time. It shows a picker for a
    provider that does not exist, or leaves out one that does.

    `tests/test_model_catalog.py::TestOneAnswerPerQuestion` is what makes that a
    failing build instead — and it requires every provider to appear on **this
    page**.

Every key in either catalog file has to name a provider `PROVIDERS` has. So does
every entry in the image catalog. And every provider has to appear on this page.
Adding the twenty-ninth is one edit plus whatever that test then asks for.

Two crossings are worth knowing about, because they are lookups that can answer
nothing:

- The price snapshot spells four providers differently — `xai` is `x-ai`,
  `bedrock` is `aws`, `google_cloud` is `google`, and `openai_codex` is priced as
  `openai` — and `_PRICE_PROVIDER_ALIASES` bridges them.
- The image catalog carries its own `provider` and `prefix` pair, which is a third
  vocabulary again.

## Which models a provider offers

The model-id field is populated from two sources, in this order — and from neither,
for seven providers, which the answer says out loud.

### Live

Live catalog endpoints provide the current model lists for these providers:

`anthropic`, `openai`, `google`, `openrouter`, `groq`, `mistral`, `together`,
`cohere`, `deepseek`, `xai`, `sambanova`, `vercel`, `ovhcloud`, `huggingface`,
`cerebras`, `fireworks`, `nebius`, `moonshotai`, `zai`, `alibaba`,
`kimi_code`, `alibaba_coding_plan`, `opencode_go`, `ollama_cloud`, `cliproxyapi`, `nous_portal`,
`inception`, `cline`, `martllm`, `requesty`, `atlara`, `straitly`, `bf16`, `cheaper_inference`, `hopscotch`, `voight`, `nodecode`, `trustedrouter`, `xindu`, `aiapi_network`, `quicksilverpro`, `chutes`, `synthetic`, `llmtr`, `otari`, `stav`.

The response shapes disagree — the array sits at `data`, at `models` or at the
document root; the id is `id`, `name` or `model`; Gemini prefixes it with
`models/` — so each is described by data rather than by a branch. Cached in-process
for an hour; these lists move on the order of weeks.

**Seven of them need no credential at all**: `openrouter`, `nodecode`, `trustedrouter`, `sambanova`,
`vercel`, `ovhcloud` and `huggingface` — which is what makes them worth having: the picker
fills in before anybody has stored a key for that provider. The remaining providers are
asked with the organization's own key when there is one.

Five providers still publish nothing this can read: `github` (its catalog path is
gone), `heroku`, `azure`, `google_cloud`, and a `litellm` proxy whose list is
whatever the deployment put behind it. `ollama` answers on the deployment's own
network rather than at a fixed host, so it is not listed either.

**Bedrock reads availability metadata with the selected key pair.** An AWS key pair is not a bearer token. The picker calls `ListInferenceProfiles`, `ListFoundationModels` and `GetFoundationModelAvailability` in the selected key's Region. It keeps active system profiles returned for that source Region, including `au.` profiles from Sydney, without inferring availability from an ID prefix. See [AWS source-region profiles](https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-support.html).

Destination foundation-model ARNs identify each profile's model. Missing or inconsistent profile identities produce a metadata error. Direct models are offered only when metadata declares `ON_DEMAND`, no retained profile covers them, and local Region availability is confirmed. An unauthorized account, an unavailable entitlement or a failed (`ERROR`) agreement excludes either kind. A third-party model the account has never run reads `NOT_AVAILABLE` until its first invocation creates the Marketplace agreement, so that status, and `PENDING`, do not exclude it; a system profile may route to other Regions when direct inference is unavailable locally.

The foundation catalog is read without a `TEXT` filter. Profiles inherit output modalities only from matching model metadata. Declared `EMBEDDING`- or `IMAGE`-only choices are marked not chat-capable. Missing modalities remain unknown and do not establish `Converse` support. Listing never calls `Converse` or `InvokeModel`, submits a prompt, or creates a Marketplace agreement.

Availability metadata does **not** prove effective invocation IAM/SCP permissions,
cross-Region routing, quotas or Anthropic's First Time Use form, which older Claude
models still need once per account. Verify the chosen profile through an explicit
agent test or run before relying on it. Results are cached for an hour per
organization and full credential version; refreshing rereads metadata. Without a
selected key pair, Bedrock stays `unlisted`.

!!! warning "An empty modality list means *not stated*, never 'text only'"

    `openrouter` and the Hugging Face router both carry
    `architecture.output_modalities`, and a listing entry may name that path.
    Bedrock also reads `outputModalities` from foundation-model metadata.
    Inference profiles inherit them only when matching metadata states them.

    A client filtering on it must treat absence as unknown, or it hides models that
    work. It is metadata a client may narrow on; it is *not* how the image
    capability picks its models, which is a catalog file plus the SDK's own answer
    about which providers can draw at all — see
    [Image generation](reference/capabilities.md#image-generation).

### Curated

A short list per provider, used when the provider publishes nothing, when the call
fails, or when there is no key to make it with.

It lives in `backend/app/core/catalog/curated_models.json` beside the other
deployment catalogs, so adding a model is one entry rather than a Python edit — and
the listings themselves are `model_listings.json` in the same directory, which is
what makes a new provider's endpoint data too.

It is deliberately short, and deliberately **not** taken from `genai-prices`, which
is already a dependency and does list models.

That is a *price* dataset. It carries `ada` and `babbage` under OpenAI, `claude-2`
under Anthropic, 690 rows under OpenRouter, and it marks almost nothing deprecated
— sorted alphabetically, the first thing a picker would offer for OpenAI is `ada`.
A short current list beats a long misleading one.

What the library *is* used for is the half that rots. **Every context length comes
from the snapshot at read time**, so no window is written down here; two that were
had already gone stale, one of them recorded twice with two different figures.

And a curated id the snapshot has never heard of fails the test suite, which is how
a typo or a retired model is caught rather than shipped as a dropdown the provider
answers 404 to. A model the snapshot knows but does not price simply has no window,
which is the null described below.

The subscription picker reads the deployment’s curated list when opened. It has no live account-specific catalog. GPT-6.2 entries were checked against the Codex app server and leave context blank until the pricing snapshot records it.

| Provider | Curated ids |
|---|---|
| `anthropic` | `claude-opus-5`, `claude-sonnet-5`, `claude-fable-5`, `claude-haiku-4-5` |
| `openai` | `gpt-5.6-sol`, `gpt-5.6-terra`, `gpt-5.6-luna`, `gpt-5.3-codex` |
| `openai_codex` | GPT-6.2 Sol and Astra, GPT-6.1 Sol and Terra, GPT-6 Sol, Astra and Luna, and the earlier Codex IDs |
| `google` | `gemini-3.6-flash`, `gemini-3.5-flash`, `gemini-3.5-flash-lite`, `gemini-3.1-pro-preview` |
| `deepseek` | `deepseek-v4-pro`, `deepseek-v4-flash` |
| `xai` | `grok-4.5`, `grok-4.3` |
| `groq` | `openai/gpt-oss-120b`, `llama-3.3-70b-versatile` |
| `openrouter` | five common cross-provider ids |

### Neither, and it says so

Six providers publish no listing this platform can read and have no curated entry
— `github`, `heroku`, `ollama`, `litellm`, `azure` and `google_cloud` — and so
does `bedrock` until a key pair is selected.

The response's `source` is `unlisted` for those, **not** `curated`. An empty
shortlist is not a shortlist, and claiming one is what turns "this platform cannot
enumerate this provider" into "this provider has no models" (#923). The picker asks
for the id instead.

`ollama` and `litellm` are the ones worth wiring — both publish an OpenAI-shaped
`/v1/models` at the endpoint the profile already stores — and that needs the
listing to be told a base URL, which a fixed `ListingSpec.url` cannot be.

Neither source is authoritative, which is why the field stays free text.

## The window a model accepts is read once and kept

A listing usually carries how many tokens the model accepts, and the profile
records it as `context_length` when it is created.

That number is what [context management](reference/capabilities.md#context-management)
triggers on: compacting at a fraction of the window is the only setting that stays
right when an agent moves to another model.

!!! danger "Why it is stored rather than resolved per run"

    The request path must not call a provider, and the only thing it could
    otherwise consult is the bundled price snapshot — which is wrong here in the
    direction that breaks a run.

    That snapshot records 1,000,000 for `anthropic:claude-sonnet-4-5` against a
    real 200,000, so a trigger at 90% lands above the real ceiling and compaction
    never fires before the provider refuses the request.

Null means **not recorded**, not zero: a profile older than the column, a provider
that publishes no length, a curated list, or a listing that could not be reached.
The capability then resolves the window itself, exactly as it did before.

If you know better than both, set `context_window` on the binding. A provider
publishes the maximum a model *can* be made to accept, and a beta- or tier-gated
deployment gets less.

A chain of fallbacks carries the **primary's** number. Compaction is sized for
the model a run starts on, because which model a request reaches is not known until
one has refused.

## What a run costs

Prices come from a bundled
[`genai-prices`](https://github.com/pydantic/genai-prices) snapshot. Nothing phones
home for them, which means two things worth knowing:

- A model too new for the snapshot is **unpriced**, and a run containing one is
  recorded as *partially priced* rather than as costing nothing. A budget that
  silently treated an unknown model as free would be a budget with a hole in it.
- An aggregator's `vendor/model` the snapshot does not list is priced as the
  vendor's own model, with a dotted version also tried with dashes:
  OpenRouter's `anthropic/claude-sonnet-5.5` costs what Anthropic's
  `claude-sonnet-5-5` does.
- Updating prices is a dependency bump.

OpenRouter is the exception: a run is charged the cost OpenRouter reports for each
request, which also prices a model the snapshot does not list. See
[A cost that could not be measured says so](governance.md#a-cost-that-could-not-be-measured-says-so).

You can override automatic token prices in a model profile's **Pricing** section.
Set input and output rates per million tokens in the selected currency (USD by default); cache read and write rates
are optional and inherit the input rate when empty. An explicit zero is a price.
The API exposes the same document as `custom_pricing`; omit it to keep the saved
setting on update, or send `null` to restore automatic pricing.

Changing or restoring prices requires `budgets:manage`, in addition to model connection management. That permission also applies when changing the key, endpoint, `extra_body` or `extra_headers` of a profile with custom prices: raw request settings can change which model runs or which account pays. Other generation settings, such as temperature, retain their existing permissions.

Subscription profiles support the same optional token prices; these measure budget usage, not subscription allowance. Original provider bills remain available in usage metadata when custom rates override accounting.

Custom rates take precedence over catalog prices and provider-reported bills.
They follow the profile that actually answers, including fallbacks, delegates
and models without a key. Cache tokens are charged once, using normalized usage.
Estimates use the profile's rates when they would otherwise use catalog prices;
estimates based on historical runs remain based on those recorded costs.

Changing a price affects newly resolved usage without rewriting historical run
or message costs. Invalid token counts or omitted usage remain partially priced;
known subtotals are retained, and an active dollar budget refuses further requests
after incomplete custom-priced usage. Automatic mode
preserves the existing catalog and provider-bill resolution. The form shows
indicative base-tier catalog rates where available; a provider's actual bill is
known only after the request. Custom prices do not configure realtime voice or
unit-priced image, audio and video generation.

A keyless model's priced requests count toward organization spending and budgets.
They have no [vault secret](secrets.md) to attribute a key-level report to.

Cost is checked *before* each model request and recorded even when the run fails.
See [Budgets](governance.md#budgets).

Custom pricing carries a `currency` code, independently of the organization and
UI language. Deployment administrators configure manual rates in **Currencies and
exchange rates** under administration settings. Rates are currency units per USD:
with EUR at `0.9`, a `9 EUR` cost records `10 USD`. Usage retains the original
amount, currency and applied rate; later changes do not rewrite that USD cost.
Zero costs record as `0 USD` even if the currency's rate is unavailable. A
spending cap requires a configured exchange rate before inference if any of the
profile's token prices can incur a charge, including cache reads and writes.

Saving custom prices in a currency other than USD requires a configured exchange
rate. Administrators cannot remove a rate still used by any model profile, including
when resetting deployment settings to environment defaults. Change those profiles'
pricing currency or restore automatic pricing first. Rate changes affect future
model costs; retained costs and organization reporting quotes stay unchanged.

Workflow statistics, dashboard spending, run history, conversation costs and budget headroom use the organization's persisted reporting quote. It is captured at organization creation, an explicit currency preference/default change, or migration/startup reconciliation. Pricing-rate edits do not refresh it. An explicit currency preference change changes displayed equivalents, never stored USD receipts or limits. Missing reporting quotes stay visibly unknown.

Limit forms use that same quote. Original configured amount, currency and quote are retained beside the accounting USD limit; unrelated edits preserve them. Workflow caps, Improve budgets and cost-check criteria retain their existing enforcement semantics. Legacy agent specs still carry a float-valued USD budget and refuse a declared amount that cannot be represented exactly at that boundary. See [limit currency](governance.md#limit-currency) for the API contract.

### A delegation resolves its own profile

One run can involve several models.

A [delegate](concepts.md#delegate-vs-inline-specialist) runs on the profile *its
own* spec names, resolved when the runner walks the delegation tree. An inline
specialist that names none runs on the profile of the agent that called it — both
the least surprising answer and the only one that works when the parent's is the
only profile the author chose.

Those requests are metered against the parent run's single ledger, but they are
**priced per provider**: the delegate's guard shares the ledger, the caps and the
month's baselines, and takes its own provider.

Sharing the parent's outright would price an Anthropic delegate against OpenAI's
catalog — silently, and usually as unpriced, which under-reports the run and flags a
perfectly priceable one as a floor.

The child run row a delegation writes names the model that answered it, so the cost
dashboard groups a delegated turn under the model that actually ran rather than
under the parent's.

## Realtime models

A [voice call](voice.md) does not use a model profile. Its model is a pick from
a catalog this deployment ships, `backend/app/core/catalog/realtime_models.json`,
read by `backend/app/services/realtime_models.py` and served to the Builder at
`GET /api/v1/providers/realtime-models`. The key is named on the agent's Voice
section as a vault secret, not on a profile. That is the same shape speech to
text uses: a catalog pick plus an explicit key.

Each entry names a provider, its models, and for each model:

| Field | What it decides |
|---|---|
| `transport` | `webrtc` (the browser talks to the provider; this deployment holds a sideband) or `relay` (the audio passes through this deployment's socket) |
| `input_sample_rate`, `output_sample_rate` | The PCM rates the browser records and plays at, over the relay |
| `voices`, `default_voice` | What the Voice section offers, and what an empty choice means |
| `supports_thinking` | Whether the agent's thinking capability maps onto the model's own reasoning setting |
| `context_window` | Where a reconnect switches from replaying the turns to a summary of the older ones |
| `pricing` | `kind` (`tokens` or `per_minute`), `worst_case_usd_per_minute` for the check before a call, and `usd_per_minute` for a per-minute model |

OpenAI's `gpt-realtime` family runs over WebRTC and is the only provider tested
live. Azure OpenAI, Gemini Live and xAI run over the relay and are **not
verified live**. GPT-Live is not in the catalog: it cannot take history after a
session starts, so a reconnect could not continue a call.

**Azure is a deployment plus a base model.** A deployment's name is chosen by
its owner and says nothing about what it runs, so the Voice section takes the
deployment name as free text and the catalog model it runs as `base_model`. The
base model decides the voices and the price: an Azure call's tokens are priced
as that model on OpenAI. The endpoint and API version come from the
`azure_openai` secret.

**Prices.** Token-priced models are priced per response from the same bundled
snapshot as text runs. A per-minute model (xAI) is billed for connected time at
the catalog's `usd_per_minute`. A token-priced model the snapshot cannot price
is refused when a call starts, rather than run with a budget it cannot enforce.

## Recap

- A **profile** is a named model plus a named key, and agents point at profiles so
  that rotating either touches one row.
- **28 providers**, and the only thing this platform knows about each is the
  credential shape — construction is Pydantic AI's job.
- The model id is **free text**, because no list is authoritative.
- **Context length** is read once and stored, because the price snapshot is wrong
  about it in the direction that breaks a run.
- **Cost** comes from a bundled snapshot, an unknown model is recorded as unpriced
  rather than free, and a keyless provider records no spend at all.
- **Realtime models** for voice calls are a catalog pick plus a named key, with
  no profile; only OpenAI's are verified live.

## Setting one up

The [first-agent walkthrough](first-agent.md) does this end to end. In short: store
a provider key under **Settings → Secrets**, add a model profile naming it, then
point an agent's spec at the profile.

```bash
make platform-bootstrap BOOTSTRAP_API_KEY=sk-...
```

does all three for a new deployment.

For a regional OpenRouter API, keep **OpenRouter** as the provider and set **Endpoint** to `https://eu.openrouter.ai/api/v1` in the model form. The profile keeps its OpenRouter vault key, native model handling and cache controls. Model suggestions come from that endpoint and are cached separately; a failed regional listing does not fall back to the global catalog. For knowledge bases, set the embedding **Endpoint** separately when creating the collection or editing its embedding provider. Existing configurations keep the global endpoint. EU routing requires an eligible OpenRouter Business or Enterprise plan; [regional routing](https://openrouter.ai/docs/guides/get-started/sovereign-ai) and ZDR are separate OpenRouter policies.

A regional endpoint serves fewer embedding models than the global one: `eu.openrouter.ai` serves `mistralai/mistral-embed-2312`, `mistralai/codestral-embed-2505` and `google/gemini-embedding-2`, and none of OpenAI's. The create form offers only the models the endpoint lists, and a collection whose model the endpoint does not serve is refused, both when it is created and when it is moved there. The two Mistral models are not in the bundled price snapshot, so their spend is recorded as partially priced.

Upgrade every API and worker process before configuring regional endpoints. Earlier builds ignore the OpenRouter endpoint override.

For another endpoint with the same provider and model, choose **Add separate model** in the Builder. Its automatic name includes the endpoint, and the existing profile stays unchanged. **Update model** edits the shared profile instead. Custom catalog downloads are limited to 2 MiB, 2,048 models and bounded field lengths, with at most 16 catalogs cached per process. A compressed or oversized response leaves the model ID editable without falling back to a global listing.

## Decision models

Decision profiles use a native `decisions` API instead of text generation. Select the provider, model and vault key in the model builder. OpenAI, Google and OpenRouter offer both chat and decision APIs; TypeSafe and a custom System One endpoint serve decisions. A decision profile cannot be the conversational model of an agent or a fallback to a chat model.

The native adapters come from Pydantic AI. Current suggestions include OpenAI `gpt-6-luna`, Google `gemini-decision-1` and TypeSafe `jev-1.14.0` / `jev-latest`. OpenRouter reads its decision-model catalog separately from its text-model catalog. A custom System One endpoint requires its own URL and model identifier. Availability and account access depend on the provider; suggestions are not a guarantee of access.

Workflow **Decision models** steps select a native profile. Existing `decide.*` ids and TypeSafe key configurations still load. Answers below the configured confidence follow the `unsure` port. Credentials and authorization are checked again for each execution, and provider spend counts toward workflow and organization budgets.

Channel **Join conversations automatically** can use a native decision profile or an ordinary LLM with structured output. A native yes/no decision returns the probability of joining; a bounded numeric output preserves that probability. An LLM returns a usefulness assessment from 0 to 100, not a calibrated probability. Both compare against **Run the agent from (%)**, including the threshold itself. The classifier has no tools. Joining remains opt-in and uses the configured intervals; the main agent can use organization MCP accounts, never a participant's private credentials.

Provider references: [Pydantic AI](https://pydantic.dev/docs/ai/models/decision/), [OpenAI](https://developers.openai.com/api/docs/guides/decisions), [Google](https://ai.google.dev/gemini-api/docs/decisions-api), [TypeSafe](https://docs.typesafe.ai/models), [OpenRouter](https://github.com/OpenRouterTeam/skills/tree/main/skills/openrouter-decisions).

ElevenLabs Realtime adds `eleven_realtime_v1_mini` and `eleven_realtime_v1_max` over the 24 kHz PCM relay, using the `brian` default voice and semantic turn detection.

The SDK does not report token charges. Calls with a configured spending budget are refused before connecting; calls without a spending budget retain the time cap and record connected audio as a cost floor, not a full bill. The catalog audio rate is $0.08/minute ($0.16 burst); token charges are additional. The 16k context value is a conservative platform history-seeding budget, not a published vendor context window. The integration is tested offline against SDK construction and controlled transports, not live accounts. [SDK](https://pydantic.dev/docs/ai/api/realtime/elevenlabs/), [ElevenLabs API pricing](https://elevenlabs.io/pricing/api).

## GitHub Copilot accounts { #github-copilot-accounts }

**GitHub Copilot** (`github_copilot`) uses Pydantic AI's Copilot model dialect, distinct from GitHub Models (`github`). It sends explicit vault credentials to the fixed `https://api.githubcopilot.com` gateway, with AgenticOS integration identity and no VS Code editor headers. Request settings cannot override the account or integration identity. Custom and Enterprise gateways are not supported by this integration.

A model administrator can configure an approved profile with a Copilot bearer token in the vault. Do not use a general GitHub API token as evidence of Copilot access. Select personal model credentials on a shared agent to let each member connect their own account through chat settings. A deployment administrator must first set `GITHUB_COPILOT_OAUTH_CLIENT_ID` to AgenticOS's own GitHub OAuth App client ID with device flow enabled. The member opens GitHub's authorization page, approves the code shown in AgenticOS and checks authorization. No device code or token appears in a URL. Reconnect repeats this flow; disconnect removes the private stored token, while OAuth revocation is done separately in GitHub settings.

GitHub authorization alone is insufficient: before saving the personal token, AgenticOS verifies that this account and application advertise the selected model on `/chat/completions`. Catalogs are account-specific, filtered by supported endpoints, and have no global fallback. Copilot's Responses, Messages, embeddings and realtime interfaces are not offered. Personal connections retain the existing signed-in web-chat restriction and cannot fall back to an organization key or another provider.

The device flow accepts non-expiring OAuth App grants. Expiring or refreshable GitHub App grants are explicitly refused; their renewal is not implemented, and refresh tokens are never silently discarded. Missing entitlement, policy, revocation and quota failures require reconnect or account action. Model names alone do not establish a subscription bill: Copilot plan usage is unpriced until a USD billing contract is verified; quota fields are not interpreted as dollars. Real-account acceptance for AgenticOS's own OAuth application and integration identity remains pending. See [Pydantic AI Copilot](https://pydantic.dev/docs/ai/models/github-copilot/) and [GitHub OAuth setup](https://docs.github.com/en/copilot/how-tos/copilot-sdk/setup/github-oauth).

## Official ChatGPT plan usage

**ChatGPT plan usage (official)** uses an application-specific grant and the public Responses API. **ChatGPT (Codex subscription)** remains the separate Codex backend integration. Their sign-ins, vault kinds and tokens are not interchangeable.

Official plan usage is disabled by default. An operator must verify deployment eligibility, set `OPENAI_CHATGPT_PLAN_USAGE_ENABLED=true` and persist one UUID in `OPENAI_CHATGPT_HOST_ID` across restarts and replicas. Paid or remotely hosted applications require OpenAI's approval. These settings attest eligibility; they do not obtain approval. Restore the original host UUID before reconnecting an existing installation.

Choose the official provider in the Vault or model picker, sign in and paste the final `http://127.0.0.1:1455/auth/callback?...` address. The grant is stored privately. Only its owner can spend it; shared profiles, API keys and background work cannot lend it to another person. Declining plan sharing saves the registration and grant, displays a warning and cannot enable inference. Reconnect to request consent again. Issued client registrations survive failed token exchanges; callbacks are single-use and bound to the initiating member and organization. Another sign-in supersedes earlier callbacks.

Select a model from the selected grant's live account catalog. Listings are not replaced with a global API-key catalog. Rotating tokens return to the vault with compare-and-swap checks, and every model request checks grant revocation and the owner's current membership. Delete the vault grant to disconnect locally; revoke application access in ChatGPT settings to revoke it at OpenAI. Registration metadata remains for a later reconnect.

Pydantic AI enforces streaming, `store=false`, local history replay and the supported preview dialect. Suspended-response retrieval, Batch API and unsupported hosted tools are unavailable. Official plan usage cannot participate in automatic model fallbacks. Usage remains unpriced in AgenticOS; an API price estimate would not establish the plan's charge. Account entitlement, live quota and billing acceptance require testing with an eligible account. See [OpenAI's flow](https://developers.openai.com/siwc/token-sharing-open-source) and [Pydantic AI's adapter](https://pydantic.dev/docs/ai/models/openai-chatgpt/).
