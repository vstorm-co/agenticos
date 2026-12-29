# Workflow nodes { #workflow-nodes }

Every step a workflow can contain, with what it is configured with, what it
reads, what it produces and what a failure means. The palette in the editor
lists the same nodes from the same registry. The field documentation below is
generated from the source.

A few rules hold for every node:

- **An edge sets order, and a binding carries a value.** A node's input fields
  are bound to earlier outputs, to a literal, or to a file or table reference.
  See [Configuring a node](../workflows.md#configuring-a-node).
- **A path into a free-form value is checked when the node runs.** A trigger's
  payload, a mapped record and an agent's structured answer have no fixed
  shape, so a binding such as `payload.email` is accepted at publish time and
  validated against its target when the node is dispatched. A value that does
  not fit fails the run with `INVALID_BINDING`, and the handler never sees it.
- **Resources are checked twice.** Publishing refuses a collection, agent
  version, credential or recipient that the graph's author cannot reach. Each
  run checks it again against the run's own principal, because access can be
  withdrawn in between.
- **Effect kind and retries** decide what the engine may do after a failure. A
  `pure` or `idempotent` step is retried. A step that may already have acted
  and gives no guarantee stops for a person instead. A node's own
  [policy](#error-handling) sets how often it is retried, how long a call may
  take and where a failure goes.

## Triggers { #triggers }

A workflow starts from one trigger, the node its graph begins at. Publishing a
version switches its trigger on; see
[Starting a workflow from outside the console](../workflows.md#starting-a-workflow-from-outside-the-console).
Each trigger hands the steps after it what its surface started the run with, frozen
when the run is admitted and at most `WORKFLOW_RUN_MAX_INPUT_BYTES`. A test run
started with an input of another shape fails the trigger with
`TRIGGER_INPUT_INVALID`. A second trigger, or a trigger that is not where the graph
starts, is refused at publish.

### core.input { #core-input }

**API request.** Started from an HTTP request or over a WebSocket. It hands the graph the run's input as `payload`, whatever the caller sent, and names the surface in `triggered_by`. Its id stays `core.input`, so a graph written before Manual and API were separate still starts from the API.

::: app.workflows.contracts.io.WorkflowInputPayload

Its **Input fields** make the input a contract. A field has a name, a type - text, list of text,
number, whole number, yes or no, date, choice, file or files - and whether it is required. With
neither fields nor a schema, a run takes any JSON object. With fields, **Start a run** asks for each by name,
a run whose input misses one, sends one of the wrong type or sends one not declared
is refused before it starts with `WORKFLOW_RUN_INPUT_INVALID`, and a binding to
`payload.<field>` is type-checked at publish.

**List of text** (`string_list`) accepts a JSON array of strings, for example
`{"devices": ["leaf-01", "leaf-02"]}`. Scalars and non-string items are refused.
The API accepts an empty array; a required field must be present and cannot be
`null`, while an optional field may be omitted or `null`. Downstream steps read
`payload.devices` as an array of strings.

In **Start a run**, **Test draft** and public forms, enter one item per line.
The form trims each line and drops blank lines, preserving order and duplicates.
A blank required list needs an item; a blank optional list is omitted. API values
are preserved exactly, including whitespace and empty strings. The same field type
is available on Manual, Form and Called by a workflow triggers.

**File** (`file`) and **Files** (`files`, up to 20) take files an
[App task](../artifacts.md#app-tasks) supplies, or files uploaded as the run starts:
**Start a run** and **Test draft** ask for them from disk, and the API takes them with
[`POST /api/v1/workflow-runs/with-files`](../api.md#running-a-workflow). Downstream
steps read each as a file reference - `{kind, file_id, content_type, byte_size}` -
that file steps and agent steps open. An uploaded file becomes one of the run's own
files, so run retention removes it. A reference written into the input by hand is
refused with `file_not_supplied` before the run exists. A retry and a workflow the run
calls get the same files. A Form trigger cannot declare them.

::: app.workflows.contracts.fields.InputField

#### JSON Schema input contracts { #json-schema-input-contracts }

For nested input, set the trigger's `config.input_schema` to a JSON Schema
Draft 2020-12 document. **API request**, **Manual** and **Called by a workflow**
accept this alternative to simple `fields`. Use one contract at a time: a schema
and a nonempty `fields` list cannot be combined. Public **Form** triggers keep
their simple-field contract.

The contract supports nested objects, arrays of objects, `enum`, `required`,
string lengths (`minLength` and `maxLength`), array lengths (`minItems` and
`maxItems`) and `additionalProperties`. Reuse definitions with `$defs` and local
`$ref` references. References must resolve inside the same document; external
references are refused and never fetched. An absolute or relative URI is allowed
when it resolves to a resource already supplied in the document. No user-defined Python model or caller
framework is needed.

Workflow input is always a JSON object. Publication rejects a contract when its
explicit root `type`, `const`, `enum`, static local `$ref`, or
`allOf`/`anyOf`/`oneOf` constraints prove that no object can satisfy it. This
conservative compatibility check is not a general proof that a schema is
satisfiable: restrictions involving `not`, conditionals or `$dynamicRef` can
remain undecided and are checked against actual input at admission. Primitive
and array subschemas remain supported inside object properties.

Put this configuration on a trigger to accept a customer and one or more order
lines:

```json
{
  "input_schema": {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "type": "object",
    "properties": {
      "customer": {
        "type": "object",
        "properties": {
          "name": {"type": "string", "minLength": 1, "maxLength": 120},
          "tier": {"enum": ["standard", "priority"]}
        },
        "required": ["name"],
        "additionalProperties": false
      },
      "items": {
        "type": "array",
        "minItems": 1,
        "maxItems": 100,
        "items": {"$ref": "#/$defs/line"}
      }
    },
    "required": ["customer", "items"],
    "additionalProperties": false,
    "$defs": {
      "line": {
        "type": "object",
        "properties": {
          "sku": {"type": "string", "minLength": 1},
          "quantity": {"type": "integer", "minimum": 1}
        },
        "required": ["sku", "quantity"],
        "additionalProperties": false
      }
    }
  }
}
```

Publishing freezes the schema inside the workflow version. Input is checked
against that version's contract before a run is admitted, including API,
WebSocket, MCP and child-workflow calls; tests use the draft's contract. Invalid
input returns `WORKFLOW_RUN_INPUT_INVALID` with field paths and messages. The
schema does not coerce values or insert defaults. With neither simple fields nor
a schema, including an empty schema object, the existing untyped JSON-object
input is preserved.

Raw schemas are limited to 256 KiB at publication. Before admission, the
serialized JSON validation request containing the schema and input must fit
1 MiB. Validation runs in an isolated process with a two-second deadline,
including startup. Each API or worker event loop permits at most two concurrent
validations; when both slots are busy, admission is refused immediately with
`429`. Existing simple-field contracts continue to validate inline.

Linux additionally enforces a 256 MiB address-space limit and a CPU limit.
Native macOS development retains the CPU and wall-clock limits, but has no
address-space limit because Darwin does not support `RLIMIT_AS`.

A timeout, validator memory exhaustion or validation protocol-size limit refuses admission with
`422 WORKFLOW_RUN_INPUT_INVALID`, naming `input` in `error.details.fields` and
`validation_limit` as the legacy problem's `type`. Validator startup failure,
abnormal exit (including termination by an OS resource limit), or invalid output
returns `503 WORKFLOW_INPUT_VALIDATION_UNAVAILABLE`. Neither refusal creates a
run. Diagnostics are limited to 50 entries and 4 KiB of UTF-8 JSON. When either
limit is reached, the final entry summarizes truncation. Diagnostics never quote submitted values.

Schemas or regular expressions exceeding validator nesting or repetition
limits are refused at publication instead of producing a server error.

Callers can inspect the effective contract before execution through the
[workflow input-schema API](../api.md#running-a-workflow) or
[MCP discovery](../mcp.md#workflow-and-table-tools). Existing simple-field
contracts are also exposed as JSON Schema.

HTTP discovery exposes only the first **Called by a workflow** entry, with the default entry first, because child-workflow calls cannot select another entry. Platform MCP discovery exposes only Manual/API entries supported by its run tool.

Standalone `then`/`else` branches and branches excluded by a literal boolean
`if` are checked for reference safety but do not create runtime recursion edges.

Contracts using `$dynamicRef` are limited to 2048 resolver contexts and
64 distinct resources in a dynamic scope during publication checks. Exceeding
either limit produces an explicit configuration refusal.

### trigger.manual { #trigger-manual }

**Manual.** Started by a person - **Test draft** in the editor, or **Start a run** on its
runs page. It hands the graph what **API request** does and takes the same input
fields or JSON Schema contract. The editor asks for input before the run starts.

### trigger.chat { #trigger-chat }

**Chat message.** Started by a message in the chat, with this workflow picked to
answer. Its `core.output` text is written back into that conversation.

::: app.workflows.nodes._triggers.ChatTriggerOutput

### trigger.webhook { #trigger-webhook }

**Webhook.** Started by a signed delivery to the workflow's own address, which the
first publish of the node creates along with its signing secret.

Before it is published, **Listen for test event** in the trigger's Output pane
opens a test URL for the draft for two minutes. The one call sent to it, a JSON
object, is pinned as the trigger's output, so each step after it can be tested
on a real delivery. The test URL checks no signature and never starts a run.

::: app.workflows.nodes._triggers.WebhookTriggerOutput

### trigger.schedule { #trigger-schedule }

**Schedule.** Started on a clock, in the workflow's timezone and at most once a
minute.

::: app.workflows.nodes._triggers.ScheduleTriggerConfig

::: app.workflows.nodes._triggers.ScheduleTriggerOutput

### trigger.table_record { #trigger-table-record }

**Table record.** Started by a record of its table being added, changed or deleted -
whichever its `events` name - that matches every filter. A change starts it only when a
column chosen for the table changed, when columns are chosen. Publishing it needs read
access to the table.

::: app.workflows.nodes._triggers.TableRecordTriggerConfig

::: app.workflows.nodes._triggers.TableRecordTriggerOutput

### trigger.workflow_call { #trigger-workflow-call }

**Called by a workflow.** Started by another workflow's `workflow.run` step, with
the input contract it declares - simple fields or JSON Schema, as on **Manual** -
and never by hand or over the API. The caller's input is checked against that
contract before the run starts.

### trigger.form { #trigger-form }

**Form.** Started by somebody filling in the workflow's public page, at the link the
first publish of the node creates. The page shows its title, description and one box
per field - the same fields as **Manual** - and a submission that fits them starts a
run as the member who published it. `triggered_by` is `form`.

::: app.workflows.nodes.trigger_form._handler.FormTriggerConfig

### trigger.github { #trigger-github }

**GitHub.** Started by a delivery GitHub signs for the repository, one of the events
and - when it names any - one of the actions the node names. Publishing registers the
hook through the organization's connected GitHub account when it can, or shows the
secret once to paste. `triggered_by` is `github`.

::: app.workflows.nodes.trigger_github._handler.GithubTriggerConfig

::: app.workflows.nodes._triggers.GithubTriggerOutput

### trigger.gmail { #trigger-gmail }

**Gmail.** Started by a new message in the organization's connected Gmail mailbox
that fits every filter set, read at the mailbox's **Check for new mail every**
interval (a minute by default). Publishing is refused until a mailbox is connected.
`triggered_by` is `gmail`. **Sender contains** matches the sender's address, not the
display name: `@acme.com` is that domain exactly, not its subdomains. With it set,
the message must also pass the authenticated-sender check (DMARC, or a DKIM signature
from the sender's domain). Mail labelled `SENT`, `DRAFT`, `SPAM` or `TRASH` is
skipped unless **Label** names it.

The output carries the thread - `thread_id`, `rfc_message_id`, `in_reply_to`,
`references`, `received_at` - and the `html` body, read up to 20,000 characters. The
sender writes the header fields, so they thread a reply and prove nothing about who
sent it.

A run the mailbox started stores the message's attachments as files of the run, but only
when the workflow reads them: a graph that binds neither the trigger's `attachments` nor its
whole output leaves every attachment `not_fetched`. Each stored file counts against the
organization's file quota, and anybody can mail a trigger that sets no **Sender contains**,
so bind `attachments` only when a step needs the files.

A mailbox lists at most 20 per message and only the first 10 listed are considered, up
to 25 MiB together, each within the chat-upload size limit and file type allowlist
and the organization's storage quota. An attachment left out keeps its place in
`attachments` with a `reason`: `too_many`, `too_large`, `type_not_allowed`, `quota`,
`unreadable` or `not_fetched`. A run the mailbox did not start - a test run - reads
nothing, so every attachment is `not_fetched`.

`unreadable` is an answer of 400, 401, 403 or 404 for the attachment, or a mailbox
grant that is missing, switched off or cannot be renewed. Any other provider failure
fails the step with `MAIL_ATTACHMENT_UNREACHABLE`, which is retried. Both mail
triggers take outside input.

::: app.workflows.nodes.trigger_gmail._handler.GmailTriggerConfig

::: app.workflows.nodes._triggers.EmailTriggerOutput

::: app.workflows.nodes._triggers.MailAttachment

### trigger.outlook { #trigger-outlook }

**Outlook.** Started by a new message in a folder of the organization's connected
Microsoft 365 mailbox that fits every filter set, read at the mailbox's **Check for
new mail every** interval (a minute by default). Publishing is refused until a
mailbox is connected. `triggered_by` is `outlook`. Microsoft Graph is read one folder
at a time, so **Folder** and **Shared mailbox** are where the poll looks as well as a
filter, and the first read of a folder starts at the moment the workflow was
published or last switched on. Naming a shared mailbox the organization's Microsoft
grant can open takes the permission to manage connections, as it does for Outlook
agent triggers; every publish that names one needs it, because whoever publishes becomes the member
the mailbox is read as, and a message reaching a workflow whose publisher no longer
holds it starts no run. **Sender contains** matches the sender's
address, as for Gmail, and needs mail the sender's domain authenticated or that came
from inside the tenant. A folder or shared mailbox Outlook says cannot be read
switches the workflow off, with `mailbox_folder_unreadable` in the audit log. A
stored configuration that no longer validates is skipped by the poll. The attachments
are staged as for [trigger.gmail](#trigger-gmail), and `labels` holds the message's
categories. Its output is the one of [trigger.gmail](#trigger-gmail).

::: app.workflows.nodes.trigger_outlook._handler.OutlookTriggerConfig

### trigger.channel_message { #trigger-channel-message }

**Channel message.** Started by a message to one of the organization's Slack,
Mattermost or Telegram bots that the bot would have answered with its own agent and
that fits the node's filter. Publishing it needs `channels:manage`, checked again at every
message, and a bot's
messages start one workflow at most. `triggered_by` is `channel_message`.
A Teams bot is refused at publish and on a test run; a Teams listener published before
that hands its messages back to the bot's agent.

::: app.workflows.nodes.trigger_channel_message._handler.ChannelMessageTriggerConfig
    options:
      show_bases: false

::: app.workflows.nodes._triggers.ChannelMessageTriggerOutput

### trigger.workflow_failed { #trigger-workflow-failed }

**On failure of a workflow.** Started once for each real run that fails of a
workflow whose settings name this one as its error workflow, as the member who
chose it. A run this trigger started never starts an error workflow itself.

::: app.workflows.nodes._triggers.WorkflowFailedTriggerOutput

## core.output { #core-output }

What the workflow answers. Its bound fields become the run's `output`, which
the API returns and the invoking surface delivers. It has the same fields as
`agent.run`'s output, so an agent's answer binds straight across. An output
with nothing bound is an empty answer. A run answers once, so publishing refuses
a graph with two of these steps that can both run in one run.

::: app.workflows.contracts.io.WorkflowOutputPayload

## webhook.respond { #webhook-respond }

**Respond to webhook.** Answers the delivery that started the run with a status
(200 to 599), headers and a JSON `body` bound from an earlier step. A delivery to
a graph holding this step waits for it instead of taking `202`, for at most
`WORKFLOW_WEBHOOK_RESPONSE_TIMEOUT_SECONDS`. The first respond step to complete
is the answer, a retry of the same delivery gets it again, and the run goes on
after it. A run that ends without reaching the step answers `202` if it
succeeded and `500` if it did not. Publishing refuses a graph with two of these
steps that can both run in one run. Headers the API's own response owns are
refused at publish: framing, `Content-Type`, `Set-Cookie`, and the CORS and
browser-policy headers.

::: app.workflows.nodes.webhook_respond.WebhookRespondConfig

## data.map { #data-map }

Workflow expressions support numeric `+`, `-`, `*`, `/` and `%` and list slices such as
`source[1:]`. Map exposes `source`, If and Switch expose `value`, and Filter and Edit fields
expose `item` and `index`. In these steps a top-level `@` means the wrapper. To check for
results, use `length(value) > 0`. In a node output binding, `expression` applies to the
selected value after `field_path`.

Builds a small typed record from earlier outputs. Each mapping reads one value
with a JMESPath expression and converts it to `string`, `number`, `integer`,
`boolean`, `json`, `file_ref` or `table_ref`. A value that cannot be converted
fails with `MAPPING_COERCION_FAILED` and names the field.

::: app.workflows.nodes.data_map._handler.DataMapConfig

::: app.workflows.nodes.data_map._handler.FieldMapping

## data.value { #data-value }

**Data** holds one value for later steps: an object, a list, or a single number,
text or boolean. Type it in as JSON, or bind it whole from an earlier output. The
step hands it on unchanged as `value`, and a later step binds to the whole value
or to a path into it, such as `value.customer.email`.

The value is set once per run and is never overwritten. A step's output is fixed
when the step completes, so no later step can change it: Data is a named
constant, not a variable. To change a value, add a step that builds a new one
from it. To collect values from the items of a loop, use `loop.yield`. A draft
run of a Data step with no value fails with `DATA_NOT_SET`.

## data.filter and data.combine { #data-filter-and-data-combine }

**Filter a list** keeps the items of a bound list for which a JMESPath condition
over `item` and `index` holds, and says how many it dropped. **Combine lists**
makes one list of `first` and `second`: `append` puts one after the other,
`by_position` merges the objects at the same position, and `by_key` merges into
each object of the first the second's object with the same `key`. Where both have
a field, the second's wins; merging item by item needs objects, and fails with
`COMBINE_NEEDS_OBJECTS` otherwise.

::: app.workflows.nodes.data_filter._handler.DataFilterConfig

::: app.workflows.nodes.data_combine._handler.DataCombineConfig

## text.compare { #text-compare }

**Compare texts** scores how alike two texts, `a` and `b`, are: 1 when they are the
same once the ignored differences are set aside, 0 when they have nothing in common.
It calls no model and costs nothing, and the same two texts always give the same
numbers (scores are rounded to six places). The **method** says what is counted:

- `char_ratio` (the default) is the share of characters an editor would not have to
  touch, from the exact edit distance over characters.
- `token_f1` is the share of words the two texts have in common, order ignored.
- `line_diff` is the share of lines that are unchanged.

Composed and decomposed accents are never an edit, and nor are line endings. The
rest is up to the step. **Ignore whitespace** is on by default: it collapses the
spacing within a line, trims each line and drops blank lines. Line breaks still
count, so only `token_f1`, which counts words, ignores where a line ends. **Ignore
case** and **Ignore punctuation** are off by default. The words of `token_f1` are
runs of letters, digits and underscores: it splits on apostrophes and does not
segment text written without spaces.

**Leave out quoted mail and signatures** drops every line whose first
non-whitespace character is `>` (indented quotes too), the attribution line above
a quote, and everything after a `-- ` or bare `--` signature separator or an
`----- Original Message -----` line. It is a heuristic for plain-text mail: it
does not catch HTML quotes, a reply whose quote is not marked with `>`, an
attribution wrapped over two lines (it stays in) or a signature with no separator.

Each text is at most 100,000 characters, counted before any normalising; scoring two
texts of that size takes a few seconds. A longer text ends the run with
`INVALID_BINDING` before the step runs, so `error.handle` cannot route it. A step
with nothing bound to `a` and `b` fails with `TEXT_COMPARE_NOT_CONFIGURED`; one
bound and the other not ends the run with `INVALID_BINDING`. Empty texts are
allowed: two empty texts score 1, one empty text scores 0. The palette draws the
step with a diff icon, under the data steps.

::: app.workflows.nodes.text_compare._handler.TextCompareConfig

::: app.workflows.nodes.text_compare._handler.TextCompareOutput

## html.parse { #html-parse }

Since 1.72.0, document selectors and link extraction exclude inert `<template>` contents. Selecting `template` itself still returns its HTML and text. Soup Sieve 4 also aligns form-state selectors with browser behavior; review workflows that depend on the previous matching rules when upgrading. Selector matching is cached; reader time and memory limits remain in place.

**Parse HTML** reads HTML into its text, its links and the elements a CSS selector
picks. It is for the HTML a flow meets: a mail body, an `http.request` body, a page
`http.download` stored. `text.extract` reads documents, not markup - it would hand
the tags back as the text. Bind either `html` (at most 2,000,000 characters) or
`file` (at most 5,000,000 bytes, checked before the file is read), not both. A file
is decoded from its byte-order mark, its `<meta charset>` or its bytes, lossily if
need be, and its declared type is not checked: a PDF reads as garbled text and is
not refused. A NUL character reads as U+FFFD.

The step has three outputs, each bounded:

- `text` is the readable text as Markdown, cut at **Most characters of text**
  (100,000 unless set; `text_truncated` says it was cut). Headings, lists and code
  stay; scripts, styles, menus (`nav`), footers and the `<head>` do not. A knowledge
  collection's web connector reads a page the same way. `title` is the page's
  `<title>`, cut at 500 characters, or null when the page has none (an
  empty `<title>` too).
- `links` holds every `a[href]` once, in document order, with the text of its first
  anchor (cut at 500 characters). A link is resolved against **Base address** when
  one is set, and kept as written when not. Links to `javascript:`, `vbscript:` and
  `data:` addresses are left out, so a later step that requests every link is never
  handed a script, and so are an `href` over 2,048 characters and one that cannot be
  read as an address. At most 500 links are kept and the first 5,000 anchors are
  looked at; `links_truncated` says the page had more.
- `matches` holds the elements **CSS selector** picks, in document order, at most
  **Most matches** (20 unless set, up to 200); `match_count` says how many the
  selector picked before the cut. Each match has its `text` and outer `html` (both
  cut at 10,000 characters) and its first 50 `attributes`, a multi-valued one such
  as `class` joined by spaces and each value cut at 2,000 characters. With no
  selector there are no matches. A selector that is not valid CSS is refused at
  publish, naming the field.

Nothing is fetched and nothing runs. No image, stylesheet, **Base address** or link
is requested, a script is only text, and the parser is the standard library's, not
an XML parser, so no entity is expanded from outside the page.

The parse runs in a child process with 20 seconds of wall-clock time, a CPU limit and
a memory limit, because a selector such as `p div div` over deeply nested markup can
take minutes. When the 20 seconds pass the child is killed and the step fails with
`HTML_TOO_COMPLEX`, which is not retried. The work for each anchor and each match is
bounded too, so one page cannot make the step slow or its output large.

| What happened | Result |
|---|---|
| No settings or no input | `HTML_PARSE_NOT_CONFIGURED` |
| `html` over 2,000,000 characters, or both `html` and `file` bound | `INVALID_BINDING`, before the step runs |
| The file is missing, or over 5,000,000 bytes | `FILE_NOT_FOUND`, `FILE_TOO_LARGE` |
| No decoder can read the bytes, or the reader process dies | `HTML_NOT_READABLE`, its `reason` detail says which |
| The page takes over 20 seconds | `HTML_TOO_COMPLEX` |

`INVALID_BINDING` ends the run before the step runs, so `error.handle` cannot route
it; an oversized file is the `FILE_TOO_LARGE` the step fails with, which it can.
The palette draws the step with a code icon, under the data steps.

::: app.workflows.nodes.html_parse._handler.HtmlParseConfig

::: app.workflows.nodes.html_parse._handler.HtmlParseOutput

## Transform { #transform }

The **Transform** steps reshape a list of objects without a code step. Each takes
`items`, a list bound from an earlier step, and most hand on `items`, so they
chain.

| Step | Does |
|---|---|
| `transform.edit_fields` | Sets fields from JMESPath expressions over each `item`, removes fields, or keeps only the ones set |
| `transform.sort` | Sorts by fields in turn, ascending or descending |
| `transform.limit` | Keeps the first or the last items |
| `transform.remove_duplicates` | Keeps the first of each set of items equal on the fields named, or on the whole item |
| `transform.aggregate` | Collects each field's values across the items into one list per field, as `values` |
| `transform.split_out` | Turns a list inside each item into items of their own |
| `transform.summarize` | Counts, sums, averages, finds the least or greatest, or counts the distinct values, by group |
| `transform.date_time` | Now, or a bound `value` moved by an amount, written out in a timezone - the workflow's unless the step names one |
| `transform.crypto` | Hashes or base64-encodes the bound `text`, or makes a UUID or random hex |

A field is a dotted path, `customer.email`, and an item without it is never an
error. Sort puts it last, Remove duplicates treats "missing" as a value of its
own, Aggregate and Summarize leave it out, Split out keeps the item as it is, and
Edit fields sets `null` where its expression finds nothing. Crypto is not for
secrets: nothing in it is keyed.

Chained, they answer common questions with no code step:

- **The best leads, once each** - **Remove duplicates** on `email`, **Sort** by
  `score` descending, **Limit** to 10, then **Edit fields** keeping only `name` and
  `score`, ready for a message.
- **Totals by region** - **Split out** `lines`, so each order line is an item, then
  **Summarize** the `sum` of `amount` grouped by `region`: one item per region with
  `sum_amount`.
- **One list of addresses** - **Aggregate** `email` hands on `values.email`, every
  address in one list, for any setting that takes a list.

Each step reads `items` from the one before. `tests/integration/test_workflow_transform_composed.py`
runs the first two as written.

::: app.workflows.nodes.transform._handler.EditFieldsConfig

::: app.workflows.nodes.transform._handler.SummarizeConfig

::: app.workflows.nodes.transform._handler.DateTimeConfig

## logic.if and logic.merge { #logic-if-and-logic-merge }

`logic.if` evaluates a JMESPath condition over its bound `value` and continues
down the `true` or the `false` port. Every node on the untaken branch is
recorded as `skipped`. `value` must be bound: publishing, and a test run of the
draft, refuse the step without it; a version published before keeps running and
reads null.

`logic.merge` rejoins branches. By default it waits for **the branch that ran**: it
runs once that branch reaches it and passes the branch's output on as `value`.
Publishing checks that this is safe, and refuses a merge whose inputs can run in
the same run. Inputs that leave one step through different ports cannot, when the
step takes exactly one port per run - an If, a Switch, a decision, `ai.classify`, a
table check, an approval or a step that routes its errors. Arms of different such
steps that exclude each other, such as a nested If that shares its else, cannot
either.

A merge can take two or more ports of that step straight, with nothing
between them, such as `ai.classify`'s `needs_reply` and `unsure`: it runs once,
for the port the step took. Two edges from the same port stay refused.

Branches that run side by side, such as the legs of a [Split](#logic-split), need
**Wait for** set to **All branches** (`wait_for: all`). The merge then runs once
every input has settled and hands each branch's output on under `branches`, an
object by branch name, instead of `value`. A branch is named by its `branch_keys`
entry: the editor fills one in for each wire, from the step's name or the Split's
branch, and a step downstream reads `branches.<name>`. Publishing refuses a name
nothing has and two branches with one name.

Publishing also refuses **All branches** when an input is not certain to arrive
whenever the merge runs, naming it, and when only one input can ever run, which
needs **The branch that ran**. `branches` is stored
like any step's result: one over the inline limit fails the step with
`NODE_OUTPUT_TOO_LARGE`, so hand files on as references.

An older stored graph that waits for all branches and is reached by only some of
them fails the run with `JOIN_INCOMPLETE`, naming the merge. Publishing refuses
such a graph; the code stays as a safety net. `wait_for` and `branch_keys` have
defaults, so a merge stored with no config keeps waiting for the branch that ran.

Any step with several incoming edges is a join, and needs no merge. It runs once
every step that leads to it has settled, if at least one edge is live, and is
skipped when none is. It is skipped too when a source failed with no error route:
that failure is already the run's to report. A join's bindings may read only steps
certain to have run before it, so a join may read each leg of a parallel group but
not one arm of an If.

A rule, category, branch or choice you name becomes an output port, so it may not
reuse a port its step already has: `in`, `otherwise`, `other`, `default`,
`approved` and `rejected` on the step that has them, `unsure` on a classifier with
a minimum confidence, and `error` on a step that routes its errors. The editor
marks the name and publishing refuses it, saying which name clashes and to rename
it.

Expressions can select, filter and compare, and call a fixed set of pure
functions: `abs`, `avg`, `ceil`, `contains`, `ends_with`, `floor`, `join`,
`keys`, `length`, `max`, `merge`, `min`, `not_null`, `reverse`, `sort`,
`starts_with`, `sum`, `to_array`, `to_number`, `to_string`, `type` and
`values`. Null, `false`, and an empty string, list or object are false, and
everything else is true, including `0`. An expression that does not parse, or
calls anything else, cannot be published.

::: app.workflows.nodes.logic_if._handler.LogicIfConfig

::: app.workflows.nodes.logic_merge._handler.LogicMergeConfig

::: app.workflows.nodes.logic_merge._handler.MergeBranchKey

::: app.workflows.nodes.logic_merge._handler.LogicMergeOutput

## logic.split { #logic-split }

**Split.** Sends the run down every one of its branches at once. Each branch has a
name, which is its output port, and there are two to twenty. Nothing is chosen and
no condition is read: every branch is always taken, and the steps after them run
side by side. The step hands nothing on, so a step in a branch binds to what ran
before the Split. A branch name may not be `in`, or reuse a name the step has.

A Split cannot route its errors, because a Split that failed started no branch:
publishing refuses `on_error: route` on it, and each branch's own steps route
theirs. The branches meet again at a [`logic.merge`](#logic-if-and-logic-merge)
that waits for all of them, or at any step that has them as inputs. Any other step
may also send one port to several steps, and those steps run at once the same way;
a Split names the branches and keeps them in view.

::: app.workflows.nodes.logic_split._handler.LogicSplitConfig

## logic.switch { #logic-switch }

**Switch.** Sends the run down the first of many branches whose rule holds. Each
rule has a name, which is its branch's port, and a JMESPath condition over the
bound `value`, tried in order; `otherwise` takes the run when none holds. `value`
must be bound: publishing, and a test run of the draft, refuse the step without it;
a version published before keeps running and reads null. Its
branches rejoin at a `logic.merge` that waits for the branch that ran, which
publishing accepts because exactly one is ever taken. A rule that fails on its data fails the step with `CONDITION_FAILED` and
names the rule.

::: app.workflows.nodes.logic_switch._handler.LogicSwitchConfig

::: app.workflows.nodes.logic_switch._handler.LogicSwitchOutput

## knowledge.search { #knowledge-search }

Searches knowledge collections for a bound `query` and returns the passages as
typed sources, best first. An empty result is a successful search. A
collection that is gone, or no longer readable by the run's principal, fails
the step with `COLLECTION_NOT_ACCESSIBLE`. The step never searches fewer
collections than the graph names.

Collections that share a collection name are searched together, each under its
own base. One that shares its name with another of a different scope - an
app-wide collection and an organization's - cannot be, so publishing refuses
the step and a run fails it with `COLLECTIONS_SHARE_STORAGE`; search them in
separate steps.

A document kept in several [editions](../file-processing.md#editions-of-one-document) is searched in its current one, and `older_editions` in the output names the others. Bind the optional `document` to search one document by its name or part of it, and `edition` for another edition of it; a blank value counts as absent. A name that fits several documents fails the step with `DOCUMENT_AMBIGUOUS`, and one that fits none, or a missing edition, with `DOCUMENT_NOT_FOUND`. Neither is retried, and `details.names` lists the names that work.

::: app.workflows.nodes.knowledge_search._handler.KnowledgeSearchConfig

::: app.workflows.contracts.io.SourceRef

## knowledge.add { #knowledge-add }

Adds a bound text with a `title`, or a run file, to one to five knowledge
collections, through the same upload a collection's page uses: its own parsing
and chunking settings, the organization's budget check, and ingestion queued
rather than waited for. A text is stored as `<title>.md`, and a document of the
same name is replaced rather than duplicated, so a retry updates it. A
collection the principal may not add to fails the step with
`KNOWLEDGE_ADD_REFUSED`.

::: app.workflows.nodes.knowledge_add._handler.KnowledgeAddConfig

## Model steps { #model-steps }

Four steps ask one of the organization's models one thing, with no tools. Each
runs as the step's own agent - created on its first run, republished when its
settings change - through the same runner as `agent.run`, so the step's
`max_cost_usd`, the workflow's budget and the organization's limit are checked
before the request, its cost is booked on the run, and it shows in Activity.
Publishing checks that the author may use the model.

| Step | Does | Hands on |
|---|---|---|
| `ai.prompt` | Answers a bound `prompt` under the step's `instructions` | `text`, and `structured` when `structured_output_schema` asks for an object |
| `ai.classify` | Puts a bound `text` in one of the step's `categories`, or `other` | Leaves by the category's port, with the `category`, a one-sentence `reason`, the `text` and `confidence`; below `min_confidence`, by `unsure` |
| `ai.extract` | Pulls the fields `output_schema` names out of a bound `text`, leaving out what it does not say | `data`, an object of that shape |
| `ai.rewrite` | Summarizes (`short`, `medium`, `long`), translates into `language`, or rewrites a bound `text` in a `style` | `text` |

A classifier's categories are its ports, in order, and the model can only
answer with one of their names or `other`. An answer that is not the object a
step asked for fails it with `STRUCTURED_OUTPUT_MISMATCH`; a spent limit fails
it with `AGENT_BUDGET_EXCEEDED`.

With `min_confidence` set, the model also reports its own confidence in the
category, from 0 to 1. That is its say-so, not a probability, and it is not
calibrated: test a threshold on your own cases with the step's
[evals](../workflows.md#evals-for-a-model-step) before trusting it. The minimum
adds an `unsure` port after `other`: below it the step leaves by that port,
carrying the same output, so the `category` is still there for the workflow to use.

Without a minimum the model is not asked for a number, the prompt is unchanged,
`confidence` is null and the category always wins. An answer with no number never
leaves by `unsure`, and while the port exists `unsure` cannot be a category name.

The step leaves by exactly one port, so a `logic.merge` can rejoin its branches:
send `unsure` and a category down one path, or two categories to one log step.

::: app.workflows.nodes.ai_classify._handler.AiClassifyConfig

::: app.workflows.nodes.ai_classify._handler.AiClassifyOutput

## Decisions { #decisions }

Three steps ask a native decision model a typed question about a bound `text`. Choose a model profile with its provider, vault key and endpoint. Existing configurations using a TypeSafe key and Jev model still load unchanged. Provider capabilities determine which question shapes are accepted.

The model returns an answer and confidence. Below `min_confidence`, the step follows `unsure`; the workflow can escalate or choose another path. Native profiles use OpenAI, Google, OpenRouter, TypeSafe or a custom System One endpoint through Pydantic AI. See [decision models](../models.md#decision-models) for provider availability and the distinction from LLM assessments.

| Step | Asks | Leaves by |
|---|---|---|
| `decide.yes_no` | a yes-or-no question | `yes`, `no` or `unsure` |
| `decide.choose` | which of up to 255 options fits | `out` with the `choice`, or `unsure` |
| `decide.score` | where the text sits on a rubric of 2 to 10 levels | `out` with the `score`, or `unsure` |

Credentials and access are checked at publish and again for each execution. A removed legacy key gives `SECRET_NOT_USABLE`; a non-native profile gives `DECISION_MODEL_REQUIRED`. Provider failures give `DECISION_FAILED` under the step's retry policy. Spend counts toward workflow and organization budgets. Merge can rejoin decision branches.

::: app.workflows.nodes._decide.DecisionConfig

::: app.workflows.nodes.decide_choose._handler.ChooseConfig
    options:
      show_bases: false

::: app.workflows.nodes.decide_score._handler.ScoreConfig
    options:
      show_bases: false

## Channels { #channels }

Slack, Mattermost and Telegram each have a group of steps of their own that act
as one of the organization's bots on that platform, through the adapter its replies
already go through, so a message a workflow sends arrives as that bot, and a step
can read what the bot may read. A platform has only the steps its bots can take.

| Step | Slack | Mattermost | Telegram | Hands on |
|---|---|---|---|---|
| **Send a message** (`<platform>.message.send`) | yes | yes | yes | where it was sent |
| **Read messages** (`<platform>.messages.read`) | yes | yes | - | `messages`, oldest first |
| **List members** (`<platform>.members.list`) | yes | yes | administrators | `members`, with their platform ids |
| **Find channels** (`<platform>.channels.find`) | yes | yes | - | `channels` |

A step takes a bot of its own platform only, and a bot speaks for the whole
organization, so acting as one needs `channels:manage`: the graph's author to
publish, the run's principal on every run. A bot deleted, switched off or of another
platform stops the step with `CHANNEL_NOT_USABLE`. A platform that refuses a call at
run time fails it with `CHANNEL_UNSUPPORTED`, and one that does not answer with
`CHANNEL_CALL_FAILED`. Sending is never repeated on its own.

**Send a message** answers inside a thread when `thread_id` is set: Slack's thread
timestamp, Mattermost's root post id or a Telegram forum topic's number. The message
is posted into the thread, never as a quoted reply. An empty `thread_id` posts to the
channel itself. A channel or thread id with a `:` in it, or a Telegram thread that is
not a number, fails with `CHANNEL_TARGET_INVALID` before anything is sent.

A Teams bot has two steps of its own and nothing to listen with: a workflow can post
as a Teams bot but not be started by one. **Send a message** (`teams.message.send`) posts
`text` as Markdown to a team channel and hands on the `message_id` Teams gave it,
with the channel's `conversation_id` and the `thread_id` it answered in, if any.
**Update a message** (`teams.message.update`) takes those three ids and replaces the
message's text; setting the same text twice leaves the same message, so it is
retried.

The channel is the id `GET /channels/teams-conversations` lists, a team
channel the step's bot is in: another bot's channel, a group chat, or a channel Teams
says the bot left fails with `CHANNEL_NOT_IN_CONVERSATION`. `reply_to` answers in the
thread of a channel post, given that post's `message_id`; a message id Teams does not
know fails with `CHANNEL_MESSAGE_NOT_FOUND`. Bots cannot add emoji reactions in Teams,
so there is no reaction step.

A send is never retried, because a second try posts a second message. When Teams
posts the message but returns no id for it, the step fails with
`CHANNEL_SENT_WITHOUT_ID`; when Teams stops answering after the message was sent, it
fails with `CHANNEL_SEND_UNCERTAIN`. Check the channel before you run either again.

In **Send a message** for Teams, Slack, Telegram or WhatsApp, add up to three **Buttons**. A link opens an HTTPS address. A reply pauses this step until the first person in the chat picks an option. Bind `choice` in the next step to read the value, or the label if you left the value blank. Anyone in the chat can answer. Use an approval step for authorization.

Links alone continue immediately. Waiting 24 hours without a reply fails with `CHANNEL_CHOICE_TIMEOUT`. In `whatsapp.message.send`, set `channel_id` to the customer’s business-scoped user ID and leave the thread empty. The bot needs an open 24-hour messaging window or the step fails with `CHANNEL_WINDOW_CLOSED`. Each link arrives separately.

**Teams Adaptive Cards.** In either Teams step, enter `card_title` to put the required `text` in a card. You can bind `card_status`, `card_subtitle`, `card_logo_url` and up to three pairs from `card_label_1` and `card_value_1` through `card_label_3` and `card_value_3`. For example, compare *Planned* (12 units) with *Counted* (15 units). Teams controls the styling. Use public HTTPS addresses without credentials. Teams loads the logo.

Set `card_details` for extra text and optionally `card_details_label` for the toggle. Everyone who receives the card also receives the hidden text. Expanding it or opening a link leaves the workflow waiting for any reply buttons. Keep essential information in `text` for clients without the toggle.

After a choice, bind the three IDs from Send to Update. For a compact receipt, set `card_completed` to true, supply a short title and text, and omit the comparison. Update replaces the whole message and shows ✅ beside the title. Bind both `card_link_label` and `card_link_url` again to keep a link. Update accepts no reply buttons. A card over 24,000 serialized bytes fails with `CHANNEL_CARD_TOO_LARGE` before delivery.

::: app.workflows.nodes._channels.ChannelBotConfig

::: app.workflows.nodes.channel_read._handler.ChannelReadConfig
    options:
      show_bases: false

::: app.workflows.nodes.channel_read._handler.ChannelReadOutput

::: app.workflows.nodes.channel_members._handler.ChannelMembersOutput

::: app.workflows.nodes.channel_find._handler.ChannelFindOutput

## memory.observe { #memory-observe }

Record a verified Gmail or signed webhook delivery in organization memory.
This write step needs a published workflow and organization-wide `context:edit`
at publish and run time. Its configuration sets the object type, display name,
external business key and property. Draft runs return `preview`.

For [Gmail](#trigger-gmail), use the full sender address in the trigger and
configure `deadline`. The handler reads one exact `Deadline: YYYY-MM-DD` or
`Deadline: cancelled` line from the admitted message. It checks the original
mailbox authorization before writing.

For [Webhook](#trigger-webhook), the signed JSON body has `record_key`,
`object_key`, `subject`, `value`, `quote` and `effective_at`. The object
key and subject must match the step configuration. Use a string, integer,
boolean or null for the value and an ISO timestamp with an offset.

The output provides `claim_id`, `status` and `changed`. Branch on
`changed` and use [Notify members](#notification-send) when you want to
announce a revision. Duplicate, disputed and late observations report
their own status. The existing workflow delivery and node retry rules apply.

For multiple objects of the same type and property, enable **Allow a signed
webhook namespace** and configure a prefix such as `crm:deals/`. The signed
body then needs `object_name` and an `object_key` such as `crm:deals/42`.
Without the option, the key and the display name stay fixed in the workflow.
Gmail uses a fixed key.

## agent.run { #agent-run }

Asks a published agent, at the exact version the step pins or, with
`agent.follow_live`, at whichever version is live when the step runs, through the same
runner as chat and the API, with the agent's budget, approvals, guardrails and
run history.

A live version that cannot run - the agent was archived, never
published, switched off, or the run's principal lost `agents:run` - fails the step
with the registry's reason; it never falls back to an older version. The agent run
records the version that answered, and the run view shows it as "live (vN)".

The run is recorded with the surface `workflow`. Bound `sources`
are appended to the prompt as numbered context. An approval-gated tool call
parks the step, and the decision resumes the same agent run.

The existing `ask_user_question` tool also parks this step. The workflow shows `waiting_for_user`; its question card is available in the originating chat and run view. Only the person asked can answer. Answers are saved before the workflow continuation is queued, and resume the pending tool call under the current workflow budget. Reloading the page does not discard the question. Cancelling the workflow closes its waiting agent runs; unanswered questions expire after `QUESTION_EXPIRY_HOURS` (24 by default).

This applies to the step’s own agent when a signed-in person is behind the run. Public-origin runs have no person to ask. Delegates still need a live question surface. If a model batches a question with an approval-gated call, approval takes priority and that question is treated as declined when the approval resumes.

`inline` configures the agent in the step instead of `agent`, and exactly one of
the two is set. The spec is the step's, versioned with the graph: the first run
creates an agent owned by the workflow, kept out of the catalog and reached
through the workflow's access, and a run whose spec differs from that agent's
newest version publishes one first, checked as publishing an agent is. Publishing
the workflow checks the spec against its author's access. `max_cost_usd` caps one
execution: the agent stops before a model request past it, and the step fails
with `AGENT_BUDGET_EXCEEDED`.

An agent with an answer format of its own hands its object on as `structured`.
`structured_output_schema` asks for another shape in its place: the agent is run
with that schema, and an answer that breaks it is sent back to the model to be
fixed. The object is checked once more before anything downstream runs. An
agent that never produces one that fits fails the step with `AGENT_RUN_FAILED`,
and the error message says the last answer did not match the schema, or that
the model kept answering in another form. It never quotes the answer. An answer
with no object where one was asked for fails the step with
`STRUCTURED_OUTPUT_MISMATCH`.

Publishing refuses a schema the validator cannot check, such as a pattern with a
lookaround or a backreference. A step published before that refusal runs with
that keyword left unchecked.

A model that cannot be forced to call a tool while it thinks, such as Claude,
which thinks by default from the 5 family, gets the schema through its
provider's own JSON schema output instead of an `answer` tool. A schema that a
strict grammar cannot express, such as one with a free JSON value or numeric
bounds, is always sent as a non-strict tool. Such a model can answer it in text
and be sent back to try again.

| Agent run ended | Step result |
|---|---|
| Completed | Completed |
| Awaiting approval | Waits, then resumes the same run |
| Awaiting answer | Waits for the person, then resumes the same conversation |
| Budget exceeded | `AGENT_BUDGET_EXCEEDED` |
| Guardrail blocked | `AGENT_GUARDRAIL_BLOCKED` |
| Otherwise | `AGENT_RUN_FAILED`, with the reason the run stored |

Bound `attachments` are images from the run's files - a download, a rendered PDF
page, a transformed photo - shown to the agent as pictures rather than as a link it
cannot open. Only PNG, JPEG, WebP and GIF are shown. Any other file fails with
`UNSUPPORTED_ATTACHMENT_TYPE`, so read a document's text with `text.extract` first.

It is never retried automatically, because an agent may have called tools with
side effects.

::: app.workflows.nodes.agent_run._handler.AgentRunConfig

::: app.workflows.nodes.agent_run._handler.AgentRunOutput

## http.request { #http-request }

Calls an HTTP API. Every request and every redirect passes the deployment's
SSRF check and is sent to the address that check approved. A private host the operator
lists in [`OUTBOUND_PRIVATE_ALLOWLIST`](../configuration.md#project-settings) is admitted
too, but only for a URL that starts there: a redirect from a public URL never reaches it.

A URL bound from a public trigger (a webhook, a form, an email) or from an agent's tool arguments can name any listed host, so list only hosts that check their own credential.

A credential is an
[HTTP credential](../secrets.md#kinds) from the vault, and it is
sent only to the origins the secret allows. The response is read under
`max_response_bytes` and handed back without `Set-Cookie`, the authentication
headers or the token. A response that is HTML comes back as text in `body`; bind it
to [`html.parse`](#html-parse) to read its text, links and elements.

The credential goes as a bearer token, Basic authentication, a header you name
or, with `query`, a URL parameter you name. **Import cURL** in the editor reads a
command pasted from an API's docs into the method, URL, headers and JSON body. A
credential in the command is never kept in the step: the step is set to send it
the same way, and the vault form opens with it filled in.

A `GET` can page through a list with `pagination`: following a next URL the
response names, sending back a cursor, or counting a page parameter up. Each
page's `items_path` items are collected into `items`, in order. Paging stops when
there is no next page, when a page has no items, or at `max_pages`, when
`complete` is false. Every page together reads no more than
`max_response_bytes`, and a next page on another origin gets no credential.

| What happened | Result |
|---|---|
| The URL is loopback, metadata, not http(s), or private and not on the operator's [`OUTBOUND_PRIVATE_ALLOWLIST`](../configuration.md#project-settings) | `URL_REFUSED`, nothing sent |
| The URL is outside the credential's origins | `SECRET_ORIGIN_DENIED`, nothing sent |
| The connection never opened | `HTTP_UNREACHABLE`, retried |
| Sent, no answer, `GET` or an idempotency header | `HTTP_NO_RESPONSE`, retried |
| Sent, no answer, any other write | Uncertain: the run stops for a person |
| Non-2xx | `HTTP_ERROR_STATUS`, or the response as output with `on_error_status: complete` |
| Larger than the limit | `RESPONSE_TOO_LARGE` |
| A page's `items_path` finds something that is not a list | `PAGE_ITEMS_NOT_A_LIST` |

::: app.workflows.nodes.http_request._handler.HttpRequestConfig

::: app.workflows.nodes.http_request._handler.HttpAuth

::: app.workflows.nodes.http_request._handler.HttpPagination

::: app.workflows.nodes.http_request._handler.HttpRequestOutput

## mcp.call { #mcp-call }

**Call an MCP tool** calls one tool on one of the organization's
[MCP servers](../mcp.md), with `arguments` bound from earlier steps. The editor
offers the servers with their service's mark, then the tools the server listed
when it was last tested; **Refresh tools** tests it again. Each argument the
tool takes is then a field of its own, typed in or bound, as `arguments/<name>`. Only an
organization-owned server qualifies, never a member's own, and publishing
refuses a server that is not the organization's, is turned off, or did not list
the tool. The credential comes from the vault, as it does for an agent.

`approval` decides when a person approves the call first: `writes`, the
default, before any tool the server does not mark read-only; `all` before every
call; `none` never. The request goes to the **Approvals** tab, like
[human.approval](#human-approval), to `approvers` or to anyone holding
`approvals:decide`. Approved, the tool is called; rejected, the step fails with
`MCP_CALL_REJECTED`. A read-only mark is the server's own claim, so choose `all`
for a server you do not trust to make it.

The organization's [tool rules](../tool-rules.md) come on top, `none` included. A rule
that asks needs a person holding `approvals:decide`, or a consent given for this
published version; one that refuses fails the step with `TOOL_DENIED_BY_ORGANIZATION`.

The output is the answer's `text`, its `structured` data when the tool returns
some, and `is_error`. An error the tool answers with fails the step with
`MCP_TOOL_ERROR` unless `on_tool_error` is `complete`.

MCP has no idempotency key of its own. A server that takes one as a tool argument
can still be made safe to retry: set **Idempotency key argument**
(`idempotency_key_argument`) to that argument's name, and the step sends its stable
operation key there - the same on every attempt of the step, and different for each
iteration of a loop - whatever value was bound to it. The tool must declare the
argument as text.

Publishing refuses an argument that the tool's recorded
schema lacks, and a tool whose schema was not recorded passes, so test the server
first; at run time the step lists the server's tools before calling and fails with
`MCP_IDEMPOTENCY_ARGUMENT_UNDECLARED`, calling nothing, when the live schema has no
such argument. A keyed step counts as idempotent: the engine may run it again.

When the call breaks off, what happens next depends on whether it can have reached
the server:

- **Before the call** - the server could not be reached, or did not answer the
  connection or the tool listing - nothing was sent, and the step fails with a
  `MCP_CALL_FAILED` that is retried.
- **After the call, a keyed call or a tool the server marks read-only** (in the
  listing the step just read, else in the one recorded when the server was
  tested) - the same retried failure, because repeating it is safe.
- **After the call, any other tool, with no key** - the tool may have acted and no
  answer came back. The step ends **Uncertain** with *The tool was called and no
  answer came back; it may have acted*, and the run waits for a person, who looks
  at the other system before running the step again.

| What happened | Result |
|---|---|
| The server is gone or turned off | `MCP_SERVER_UNAVAILABLE`, nothing sent |
| Its credential needs authorizing again | `MCP_SERVER_UNAUTHORIZED`, nothing sent |
| The server does not offer the tool | `MCP_TOOL_NOT_FOUND` |
| The server could not be reached, or broke off, before or after a safe call | `MCP_CALL_FAILED`, retried |
| It broke off after an unkeyed call to a tool not known read-only | Uncertain: the run stops for a person |
| The tool does not declare the **Idempotency key argument** | `MCP_IDEMPOTENCY_ARGUMENT_UNDECLARED`, nothing sent |
| The tool answered with an error | `MCP_TOOL_ERROR`, or the answer as output |
| The structured answer is over 1 MiB | `MCP_RESULT_TOO_LARGE` |
| The structured answer is not JSON | `MCP_RESULT_INVALID` |
| The step names no server or tool | `MCP_CALL_NOT_CONFIGURED`, nothing sent |
| The tool is not allowed on this connection | `MCP_TOOL_NOT_ALLOWED`, nothing sent |
| A named approver can no longer decide approvals | `APPROVER_UNAVAILABLE`, nothing sent |
| The call was not approved | `MCP_CALL_REJECTED`, nothing sent |
| A tool rule of the organization refuses the call | `TOOL_DENIED_BY_ORGANIZATION`, nothing sent |

::: app.workflows.nodes.mcp_call._handler.McpCallConfig

::: app.workflows.nodes.mcp_call._handler.McpCallOutput

## notification.send { #notification-send }

Notifies organization members through the notification center: in-app, email,
push, Slack, Telegram, Mattermost, Microsoft Teams, SMS or iMessage. Recipients are members named by id. At run time each
one must still be an active member who can see the workflow, and anyone else is
dropped. If nobody is left, the step fails with `NO_PERMITTED_RECIPIENTS`. Each
person's preferences for **Workflow notifications** still apply. The step
completes when the notification is written, and email is delivered afterwards.
A retried step writes no second notification.

Private chat channels require the recipient's own explicit notification route
and channel opt-in. Selecting a channel here never grants consent or redirects
a notification to a workflow-supplied chat. The delivery sweep rechecks access,
preferences and route authority before sending. Provider delivery happens after
the step completes; completion does not prove receipt.

::: app.workflows.nodes.notification_send._handler.NotificationSendConfig

## email.send { #email-send }

Delivering providers reserve each unique recipient against shared Redis allowances before sending the whole batch: `WORKFLOW_EMAIL_MAX_PER_PRINCIPAL_PER_HOUR` (100), `WORKFLOW_EMAIL_MAX_PER_ORG_PER_HOUR` (500) and `WORKFLOW_EMAIL_MAX_PER_DEPLOYMENT_PER_HOUR` (1000). The principal limit spans keys and organizations of the same issuer. Fixed one-hour windows span runs and workers; their boundary can admit twice the allowance. Exhaustion gives `EMAIL_DELIVERY_LIMIT`; unavailable counters give `EMAIL_ALLOWANCE_UNAVAILABLE`, with no send. Reservations are conservative and not refunded after partial reservation, provider failure or cancellation. Log-only providers consume no delivery allowance. Set deployment capacity below the relay quota to leave transactional-mail headroom.

**Send an email** mails up to ten addresses from the deployment's own sender
and [email provider](../configuration.md), one copy to each, so no recipient
sees another's address. It is for people outside the organization, such as a
lead or a customer: members are reached through
[notification.send](#notification-send) and their preferences. `to`, `subject`
and the plain-text `body` are typed in or bound from earlier steps, and
`reply_to` sends replies somewhere other than the deployment's reply address.

`attachments` takes up to five files of the run, such as a PDF an earlier step
rendered or a file a form received, and sends them with every copy, at most
10 MB together. They are read before anything is reserved or sent, with the same
check as every file step: a file the run may not read fails with
`FILE_NOT_FOUND`, more than the step carries with `FILE_TOO_LARGE`, and nobody
is mailed.

The output lists the addresses the provider accepted. `delivered` is false when
the provider only logs mail, which is the development default, so a run never
claims it reached anyone it did not. A copy the provider refuses fails the step
with `EMAIL_NOT_SENT`, naming what was already sent. Mail has no idempotency
key, so a retried step sends again.

::: app.workflows.nodes.email_send._handler.EmailSendConfig

::: app.workflows.nodes.email_send._handler.EmailSendInput

::: app.workflows.nodes.email_send._handler.EmailSendOutput

## outlook.message.mark { #outlook-message-mark }

**Mark a message** gives a message in the organization's Outlook mailbox a status
people can see and filter on in Outlook. It adds `categories`, can mark the
message as read or unread, and optionally moves it into `move_to_folder`. Bind `message_id` and
`mailbox` to the output of [trigger.outlook](#trigger-outlook). The folder is written
as the trigger's folder: a well-known name or a path of display names.

Enable either `mark_read` or `mark_unread`. Leave both off to preserve the current
read state. If both are on, the step fails validation at run time before
contacting Outlook.

The step reads the message's categories first and adds only the missing ones, case
ignored. A category that somebody set by hand stays, and a retry adds nothing twice.
The change names the version of the message it was merged into, so a category that
another run or a person adds at the same moment is read again and kept.

The folder is looked up before anything changes, so a missing folder changes nothing. The
categories and the read state change next, and the move comes last. The step
hands on the id that Graph returns for the moved message, so later steps bind to
this step's `message_id`. A move into a folder that another Outlook trigger watches
can start that trigger, if the move comes within a few minutes of the message's
arrival.

The step does not create Outlook's master categories or set their colours: that
needs `MailboxSettings.ReadWrite`, which the connection does not ask for. Create each
category once in Outlook, with its colour. A category that Outlook does not know is
still added, without a colour.

Changing mail needs the delegated `Mail.ReadWrite` and `Mail.ReadWrite.Shared`
permissions, which the Outlook connection asks for beside its read permissions. A
connection made before it asked for them keeps polling, and its triggers keep
working. Only this step fails, with `OUTLOOK_WRITE_NOT_GRANTED`, until somebody with
`mcp:manage` reconnects the mailbox from the step's panel and accepts the new
permission.

The run's principal must also hold `mcp:manage`, or the step fails with
`OUTLOOK_MARK_NOT_ALLOWED`. A deleted or moved message fails with
`OUTLOOK_MESSAGE_NOT_FOUND`, and a folder the mailbox does not have fails with
`OUTLOOK_FOLDER_NOT_FOUND`. If Graph cannot be reached, throttles the step or fails
with a 5xx status, the step fails with `OUTLOOK_UNREACHABLE` and is retried. A
failure carries Graph's status and error codes, never its error text. When the move
fails after the categories or the read state changed, the failure's `applied` names
those changes (`categories`, `read`, `unread`).

::: app.workflows.nodes.outlook_message_mark._handler.OutlookMessageMarkInput

::: app.workflows.nodes.outlook_message_mark._handler.OutlookMessageMarkOutput

## human.approval { #human-approval }

**Ask for approval** stops the run until a person approves or rejects what it is
about to do, then goes on by `approved` or `rejected`. The approver reads the
step's `title` and the `details` bound to it, in the **Approvals** tab of
Activity or over `GET /api/v1/workflow-approvals`. `approvers` and
`approver_groups` name who may decide: those people and the group members
holding `approvals:decide` ([approval groups](../governance.md#approval-groups)).
They are notified in the app. With both lists empty, the active member who
started the run receives the request. Unattended runs use the workflow's owner
if they are an active member. If neither is available, organization members with
`approvals:decide` receive it. A member can decide a personal assignment from
their signed-in session. The request leads the Inbox of whoever may decide it.
Past `timeout_hours` the request expires and the step
leaves by `rejected` with `decision: "expired"`. Cancelling the run cancels what
it asked, and so does cancelling a workflow that called the run. Each run of the step asks once, so a retry or a loop iteration never
asks twice for the same thing.

Named approvers must be active members holding `approvals:decide`. Publishing checks this, and the step checks again before asking; a person who lost that permission fails the step with `APPROVER_UNAVAILABLE` rather than leaving an undecidable request.

A step can carry a **proposal**: text bound to `proposal`, such as a drafted
reply. The approver reads it next to the request. Turn `editable` on and the
queue shows it in an editor, as `text` or `markdown` (`proposal_format`) under
`proposal_label` (`Proposal` when empty), and the approver may approve a changed
version. A step with nothing bound opens an empty editor, for the case where
drafting produced nothing. `details` is unchanged and stays short; the proposal
may be up to 100,000 characters.

The approved output carries three fields besides the decision:

- `final` is the version the approver approved, the proposal itself when they
  changed nothing.
- `original` is the proposal as asked, `""` when an editable step had nothing
  bound.
- `edited` is true when `final` differs from `original`. Line endings,
  trailing spaces and blank space around the text are not a difference.

An edited version is stored with leading and trailing whitespace removed, so an
edit that begins with an indented code block loses that first indentation.

An approved request on an `editable` step also records its edit ratio, how much of
the proposal the approver changed, from `0` to `1`. The workflow's
[stats](../workflows.md#running-a-workflow) report it with the other approval
outcomes.

A step that is not `editable` shows its proposal read-only and, once approved,
hands it on unchanged as `final` with `edited` false, so later steps can bind
`final` whichever mode the step is in. A rejection or an expiry carries no
`final`. Sending an edited version to a step that is not `editable`, or with a
rejection, is refused with `422`. A decider the step does not name sees the
proposal read-only.

A step can offer **choices** instead of a plain approval, each a way of
approving: keep a draft or send it now, say. Give up to five, each with an `id`
(lower case letters, digits and underscores, not `in`, `approved` or `rejected`)
and a `label` of up to 40 characters. The queue shows one button per choice in
place of **Approve**, with the label as written and not translated, and
**Reject** stays. The step then has an output port per choice, in order, then
`rejected`, and no `approved` port: an edge from `approved` is refused when the
workflow is published.

The approver's choice is the port the step leaves by, and its `id` is `choice` in
the output. It is null when the step has no choices, for a rejection and for an
expiry. A step with no choices is unchanged: it has `approved` and `rejected`.
Approving a step with choices needs one of them as `choice`, and giving `choice`
to any other decision is refused with `422`. The stats do not split by choice.

If the workflow sends the approved `final` through [`mcp.call`](#mcp-call), set
that step's `approval` to `none`, or the person is asked twice.

::: app.workflows.nodes.human_approval._handler.HumanApprovalConfig

::: app.workflows.nodes.human_approval._handler.HumanApprovalInput

::: app.workflows.nodes.human_approval._handler.HumanApprovalOutput

## flow.wait { #flow-wait }

**Wait.** Holds the run at the step for `seconds` after it is reached, or until a
bound `until`, then goes on; at most thirty days. The step is parked on a timer
whose dispatch row comes due then, so the wait survives a worker restart and holds
no worker, and other branches go on meanwhile. A moment already past goes on at
once, and the run's deadline still applies.
A bound `until` more than thirty days after the step is reached fails the step with `WAIT_TOO_LONG`.

With **Wait for a call to the run's resume link**, the step waits instead until the
address a **Resume link** step gave is called, at most `seconds` (thirty days when
unset). `POST` that address with a JSON object, or nothing: the step hands the body on
as `body`, with `called` true, and the run goes on. Nobody calling in time, it goes on
with `called` false. A call while nothing waits - before the step is reached, after
it went on, or once the run ended - is refused with `WORKFLOW_NOT_WAITING` (409), and a
link that is not the run's answers `404`.

::: app.workflows.nodes.flow_wait._handler.FlowWaitConfig

::: app.workflows.nodes.flow_wait._handler.FlowWaitOutput

## flow.await_reply { #flow-await-reply }

**Await email reply.** Select the connected organization Gmail or Outlook mailbox,
a provider `thread_id`, an exact `expected_sender`, `not_before` and `deadline` with
timezones, and optionally an original RFC `anchor_message_id`. Outlook can name a
shared mailbox its grant can read. The step reads metadata only, every 60–3600
seconds (300 by default), using the existing durable workflow timer. It holds no
worker or model while waiting. The account and its consent generation are retained
across wakes; replacing the account never retargets the expectation.

`reply` wins when a matching, authenticated sender replied after `not_before` and
no later than the deadline. Optional RFC reply headers narrow that match; they
never authorize a sender. Sent mail, drafts, automatic replies and receipts do not
count. A final successful check with no verified match leaves by `deadline`, with
`ignored_unverified` for rejected sender matches. This means **no verified matching
reply**, not proof that nobody wrote. Unreadable, oversized or revoked mailboxes
fail explicitly and never take the deadline branch. The bounded scan admits at most
500 messages and five Graph pages. Replies arriving before the step first parks
are still considered.

The run's Steps tab shows the expectation. The principal or a workflow editor can
pause or correct it while parked (only editors for test runs); an executing check
answers 409. Pause keeps the original deadline and performs no mailbox reads.
Explicitly reviewing renewed consent accepts only the same account. A step needing
attention still requires its separate rerun decision. Cancelling the run closes
its timer and prevents downstream work. The expectation lasts at most thirty days;
the workflow's own deadline can end the run earlier. Prepare follow-ups on the
`deadline` branch with the normal notification/approval nodes; this node sends no mail.

If the deadline passes while checks are paused, the step fails without reading the
mailbox or asserting that no reply arrived. Resume or correct it before that time.

::: app.workflows.nodes.flow_await_reply._handler.AwaitReplyConfig

::: app.workflows.nodes.flow_await_reply._handler.AwaitReplyInput

::: app.schemas.reply_expectation.ReplyExpectationOutput

## flow.resume_link { #flow-resume-link }

**Resume link.** Hands on `url`, the address that resumes this run's Wait steps
waiting for a call - for a message or a request before the Wait, so whoever answers
can go on with the run. Every run has its own, made from its id under the
deployment's secret and shown to nobody else: holding it is what lets a caller
resume the run, so it is sent only where the answer should come from.

Retrying starts a different run. A Resume link step, including one called from Python, generates a link for the new run. This does not redirect an old link or resend a message that already delivered it.

::: app.workflows.nodes.flow_resume_link._handler.ResumeLinkOutput

## Error handling { #error-handling }

Every node takes an optional `policy` beside its config.

| Field | Default | Effect |
|---|---|---|
| `timeout_seconds` | none | A call still running after this long is cut off. A step with no external write, or one whose call is idempotent, fails with `NODE_TIMEOUT` and may be retried. A write that may have landed becomes uncertain and stops for a person |
| `retry.max_attempts` | `WORKFLOW_RETRY_CEILING` | Tries in total, the first included. Only a failure the node marks retryable is tried again, and publishing refuses more than one try for a step whose call is not safe to repeat |
| `retry.backoff`, `base_delay_seconds`, `max_delay_seconds` | `exponential`, `2`, `60` | The wait between tries: fixed, or doubling up to the ceiling |
| `on_error` | `fail_run` | `route` sends a failure that retries did not settle out of the node's `error` port instead of failing the run |

A node whose policy routes its errors has an extra `error` output port. It
carries the `WorkflowError`: `code`, `message`, `details` and `retryable`. The
node's normal output exists only on its other ports, so publishing refuses a
binding that reads the output on the error path, or the error on the success
path. The error port has to lead somewhere, and the two paths may rejoin at a
`logic.merge`.

When steps run in parallel, each branch has its own handler. A branch that fails
with no error route fails the run, and the steps beside it start nothing further:
their pending approvals and timers are withdrawn, and so are the agent runs they
are parked on. A step whose work was already under way finishes and is recorded as
finished after the run stopped, with its output kept. A retry of the run reuses
it instead of doing it again, and a reused Output or Respond to webhook step
reports its answer again. Publishing refuses an `error.handle` that two steps able
to fail in the same run both feed.

A step that needs attention can be settled on the run it is in. Treating it as
failed ends it with `STEP_MARKED_FAILED`, which leaves by its `error` port when the
step routes its errors, or goes to its loop's item-error policy. Failing the run
ends the run with that error however the graph is wired. Cancelling a run, or a run
failing, closes a step that needs attention too.

`error.handle` takes that error on its `in` port and leaves by the first branch
whose `code` and `retryable` both match, or by `default`, which must be
connected. `error.raise` fails its branch with a code, a message and details
that the author sets.

Some failures are never routed. Revoked access, a spent budget (the run's or an
agent's), a cancelled run, a passed deadline, the per-run node ceiling and an
effect of unknown outcome end the run however the graph is wired. A revision
conflict or a validation error can be routed but is never retried blindly,
because the same input fails the same way again.

::: app.workflows.contracts.policy.NodePolicy

::: app.workflows.contracts.policy.RetryPolicy

::: app.workflows.nodes.error_handle._handler.ErrorHandleConfig

::: app.workflows.nodes.error_handle._handler.HandledError

::: app.workflows.nodes.error_raise._handler.ErrorRaiseConfig

## Loops { #loops }

`control.foreach` runs its body once for every element of a bound `items` list,
one element at a time and in order. It then continues through its `done` port
with `results` in input order, `errors` and `count`. The body is the steps that
name the loop in `scope_id`; no wire leads into it. It starts at `loop.item`,
which provides `item`, `index` and `count`, and every step in it must be reached
from `loop.item` by the body's own wires. It ends at `loop.yield`, whose bound `value` is the iteration's
result.

No edge leads back to the loop. A step in the body may bind to anything
that ran before the loop, and nothing outside the body may bind into it.

The list is frozen when the loop starts, so an iteration never sees a source
that changed during the run. A list longer than `WORKFLOW_FOREACH_MAX_ITEMS`, or
larger than `WORKFLOW_FOREACH_MAX_MANIFEST_BYTES`, is refused rather than
truncated. An empty list gives `results: []` without running the body. Each
iteration's steps run in their own scope, with their own attempts, idempotency
keys and costs. The next iteration is scheduled in the transaction that ends the
previous one, so a restart resumes at the right index and never repeats a
confirmed write. An approval inside an iteration resumes that iteration.

With `item_error_policy: stop`, the default, the loop fails at the first failed
iteration and the error's details carry that iteration's `scope_path`. With
`collect`, the item's result is `null`, the error is added to `errors` and the
loop carries on. Loops nest at most `WORKFLOW_FOREACH_MAX_DEPTH` deep, and
every node run a run creates counts against `WORKFLOW_RUN_MAX_NODE_RUNS`. There
is no `while` loop and no parallel map.

A body may fan out into parallel legs, which run side by side within their
iteration, and an iteration ends once none of its steps is live. When a step fails
in an iteration with no error route, `collect` lets its siblings in that iteration
finish and then moves to the next item. `stop` cancels them, withdrawing their
approvals, timers and parked agent runs, and fails the loop. The next iteration
never starts while an earlier one still has a step running.

::: app.workflows.nodes.control_foreach._handler.ForeachConfig

::: app.workflows.nodes.control_foreach._handler.ForeachOutput

::: app.workflows.nodes.loop_item._handler.LoopItemOutput

## Virtual Tables { #virtual-tables }

Seven nodes read and write [Virtual Tables](../virtual-tables.md) through the same
service the console, the API and an agent's table tools use. Validation, revision
conflicts, quotas, history, receipts and audit are the same on every surface.

| Node | Does | Effect |
|---|---|---|
| `table.record.create` | Adds a record | write |
| `table.record.upsert` | Creates or updates the record with an external id | write |
| `table.record.update` | Changes some of a record's cells | write |
| `table.record.delete` | Deletes a record, keeping its history | write |
| `table.record.get` | Finds one record by id or external id | read |
| `table.record.query` | Reads one page of records, filtered and sorted | read |
| `table.create` | Creates a new table with a typed schema | write |

Each record node pins its table in its config, checked at publish against the
graph's author, and checked again as the run's principal on every run. Values are
bound and keyed by column id or by column label. A record comes back with its values
twice: `values` by column id, for bindings, and `fields` by label, to read. A key
that names no live column fails with `UNKNOWN_COLUMN`.

A write carries the step's operation key, so a retried step replays its first write.
An update, upsert or delete with no revision bound writes at the record's current
revision, read under the record's lock, and the replay holds even when the first
write already moved that revision on. A revision that moved is `REVISION_CONFLICT`, which is not retried: the same revision would
conflict again, so route it to a fresh read with `error.handle`. A missing
record is `found: false` from `table.record.get`, not a failure. `table.record.query`
reads at most 100 records a page and says `has_more`. It never reads a whole large
table on its own.

`table.create` is its own node and needs `tables:create`. Its output carries the
new table as a reference a later node's `table` can be bound to, and each column's
id by label. A table that a live workflow reads or writes, or a column it pins,
cannot be archived while that workflow's current version uses it.

Four more steps read what the organization's tables are, and change nothing.

| Step | Does | Leaves by |
|---|---|---|
| `table.list` | lists the tables the principal sees, searched by name | `out`, with `tables` and `total` |
| `table.describe` | reads one table's name and columns | `out`, with `columns` |
| `table.exists` | whether a table of this exact name exists | `yes`, with its id, or `no` |
| `table.record.exists` | whether any record matches the filters | `yes`, with the first one's id, or `no` |

`table.exists` matches the whole name without regard to case, so a workflow can
create its table the first time it runs and reuse it after. The two questions
leave by exactly one port, and a `logic.merge` can join the branches again.

`table.record.exists` and `table.record.query` accept select option labels as well as IDs in saved filters. They resolve labels against the current table before querying; unknown or ambiguous labels remain validation errors.

A filter can take its value from an earlier step. Select the column and operator,
then choose **Data** next to **Value**. For example, to read one email thread,
use `eq` on the thread ID column. In the graph, bind `filters/0/value` to the
manual trigger's `out` port with `field_path` set to `["payload", "thread_id"]`.
The first row has index 0. A missing value stops the step before the query.
Text in the configuration is literal. Filters inside a Python action stay fixed.

::: app.workflows.nodes.table_list._handler.TableListOutput

::: app.workflows.nodes.table_describe._handler.TableDescribeOutput

::: app.workflows.nodes.table_record_exists._handler.TableRecordExistsConfig

::: app.workflows.nodes._tables.TableRecordOutput

::: app.workflows.nodes.table_record_get._handler.TableRecordLookup

::: app.workflows.nodes.table_record_query._handler.TableRecordQueryConfig

::: app.workflows.nodes.table_create._handler.TableCreateConfig

::: app.workflows.nodes.table_create._handler.TableCreatedOutput

## Files { #files }

A file a step makes is stored as a file of its run and handed on as a `FileRef`: an
id, the type its bytes turned out to be, and a size. A step reads a file only if
its own run made it or the run was started with it - a `FileRef` bound in the
graph, checked at publish against a run the author can see. Any other file,
another organization's or another run's, is `FILE_NOT_FOUND`, so knowing an id
grants nothing. A run's files are listed and downloaded from its page.

| Node | Does | Effect |
|---|---|---|
| `http.download` | Fetches a file over HTTP, streamed, and stores it | write |
| `http.upload` | Sends a file to an HTTP endpoint, streamed from storage | write |
| `file.read` | Reads a file as text, a JSON value or CSV rows | read |
| `file.write` | Stores text, a JSON value or rows as a file | write |
| `text.extract` | The text of a TXT, JSON, CSV, text PDF or DOCX file | read |
| `convert.csv_to_json` | A CSV file as a JSON file of rows | write |
| `convert.json_to_csv` | A JSON list of flat objects as a CSV file | write |
| `convert.text_to_file` | Text as a TXT file | write |
| `convert.markdown_to_email` | Markdown as an email body, its table and document images attached inline | read |
| `convert.pdf_to_png` | Chosen PDF pages as PNG images | write |
| `image.transform` | Crops, resizes, rotates or converts an image | write |

`convert.markdown_to_email` turns a rich text cell or an agent's answer into an
email body. Each image the text shows from a table, or from a knowledge base
document as `picture:<id>`, is read as the run's principal and attached inline,
named in the HTML by `cid:`; a public `https://` image is left as written.

Its
`body` and `attachments` are in the shape Microsoft Graph takes, so they bind
straight into the `message` of the Outlook *Send mail* or *Create draft* step. An
image the run cannot read is `EMAIL_IMAGE_NOT_FOUND`, and images past 3 MiB in all
are `EMAIL_IMAGES_TOO_LARGE`, under the 4 MB Graph accepts in one request.

A download follows the same SSRF and credential rules as `http.request`, up to five
redirects. Its body is counted as it arrives and refused past `max_bytes`, and its
type is sniffed from the bytes, so `expected_content_types` cannot be fooled by a
header. `text.extract` does no OCR: a scanned page fails the step with
`TEXT_EXTRACTION_NEEDS_OCR` and names the pages. A corrupt document is
`DOCUMENT_CORRUPT`, a Word document that unpacks past the archive bounds a chat
upload has `DOCUMENT_TOO_LARGE`, and a password-protected PDF `DOCUMENT_ENCRYPTED`.

An image is measured before it is decoded. Its width times height, a crop box and
a requested size are each checked against `CHAT_IMAGE_MAX_PIXELS`, and the result
carries none of the source's metadata. Every step that stores a file stores a new
one on each attempt, so it is `at_least_once`.
A run's files may add up to `WORKFLOW_RUN_MAX_FILE_BYTES`, and an organization's to `WORKFLOW_ORG_MAX_FILE_BYTES`. A step whose file would pass either fails with `FILE_QUOTA_EXCEEDED` and stores nothing. To free space, delete old runs or set a run retention on the workflows that make files.

::: app.workflows.nodes.http_download._handler.HttpDownloadConfig

::: app.workflows.nodes.http_upload._handler.HttpUploadConfig

::: app.workflows.nodes.file_read._handler.FileReadConfig

CSV conversions allow at most 10,000 rows, 1,000 columns and 1,000,000 cells. Both directions bound the encoded output by the step's `max_bytes`, before storing it. PDF text extraction refuses more than 2,000 pages and stops reading pages once `max_chars` is exceeded. Literal files are checked again against the run principal's current source-workflow access at admission.

Sandbox output is also capped while streaming it from the host. A file that grows after measurement cannot bypass the remaining aggregate byte budget; the result JSON counts toward it. Finished called runs remain available until their caller ends, so retention cannot cause the waiting caller to repeat their side effects.

::: app.workflows.nodes.text_extract._handler.TextExtractOutput

::: app.workflows.nodes.convert_pdf_to_png._handler.ConvertPdfToPngConfig

::: app.workflows.nodes.image_transform._handler.ImageTransformConfig

## Python { #python }

**Python with actions** (`code.python.actions`) runs your script without a model. Available tools can be called directly with keyword arguments.

- `mcp__github__search_issues(query="repo:org/project is:open")` calls a tool on the `github` connection. The workflow uses the latest discovered tool list from enabled connections the publisher can use, filtered by each connection's allowed tools. Test a connection to discover or refresh its tools.
- `workflow__table_record_get(table={...}, external_id="ticket-42")` and `workflow__agent_run(agent={...}, prompt="Summarize this")` call catalog actions. Pass settings such as the table or agent reference alongside the action inputs. Use **Insert function call at cursor** to start from the action's signature.
- `step__save_customer(values={...})` calls an eligible canvas step named **Save customer** with its fixed settings.

Names use lowercase letters, digits and underscores. The workflow adds a suffix when names would otherwise collide. Publishing freezes the callable names and actions. Draft tests use the current catalog. Each call still checks the current permissions and follows the action's approval, budget and retry rules. For a resource selected in the script, the call checks access for the run's principal and the workflow publisher. Direct MCP calls keep write approval enabled.

For example, look up a table record with no manual binding:

```python
record = workflow__table_record_get(
    table={"table_id": args["table_id"], "schema_version": 1},
    external_id="ticket-42",
)
record["found"]
```

Choose **Bind function** to select an action and give it a Python name. After adding the binding, use the same pickers as on the canvas to set fixed options, such as a table or the people and groups who can approve an MCP call. You can edit or remove bindings in the editor.

Call a bound function with keyword arguments for the action's inputs and bindable data fields, such as a filename or URL. The function returns the same output object as its canvas step.

If you saved **Compare texts** as `compare`, `compare(a=args["expected"], b=args["actual"])["score"]` passes just the similarity score to the next step as `result`.

If you saved an MCP tool binding as `lookup`, call `lookup(arguments={"hostname": "leaf-01"})` and read its `structured` or `text` field. An action failure follows the Python step's workflow error policy, not a Python `except` clause. Use a normal result, such as an approval decision, for branches you expect.

Calls run in order, up to 100 per script. The interpreter saves its place before each call. The interpreter compresses states larger than 512 KiB. It accepts up to 4 MiB before compression and stores up to 512 KiB. In a pagination loop, clear the previous page and loop variables before fetching the next page.

An approval belongs to that call, not the entire script. A write whose outcome is unknown follows the action's own recovery rules. Retrying a failed run reuses completed calls with matching arguments; it does not silently repeat an unconfirmed write. Triggers, graph routing and both Finish steps stay on the canvas.

Replaying a stored result reserves no budget. If a pure action or an HTTP GET receives different arguments on retry, the same bound action runs again with the new values. A failed write can run in a new retry if every prior attempt recorded that it stopped before sending. A timeout after sending, or an older attempt without that evidence, is not safe to repeat automatically.

The timeout caps total Python execution time across all segments of a script. Time spent waiting for an action, approval or reply does not count. The memory limit caps the interpreter's heap while it runs.

A paused **Python with actions** step can only resume with the Monty version that saved it. Before deploying a release that changes the pinned `pydantic-monty` version, let paused scripts finish on the old version. If a script was still paused at the change, it fails with `PYTHON_CHECKPOINT_INVALID`. Use **Retry from failed step** on the run.

| What happened | Result |
|---|---|
| A call names an unbound function or an object method | `PYTHON_ACTION_UNKNOWN` |
| A call uses positional arguments or values that are not JSON | `PYTHON_ACTION_ARGUMENTS` |
| Keyword arguments do not match the bound action | `INVALID_BINDING` |
| Several calls are awaited at once | `PYTHON_ACTION_ASYNC` |
| The script makes a 101st call | `PYTHON_ACTION_LIMIT` |
| The call arguments exceed the inline byte limit | `PYTHON_ACTION_INPUT_TOO_LARGE` |
| The state exceeds 4 MiB or still exceeds 512 KiB after compression | `PYTHON_CHECKPOINT_TOO_LARGE` |
| The interpreter cannot restore a saved checkpoint | `PYTHON_CHECKPOINT_INVALID`, never bypassed |
| A bound action or its resources are no longer available to the run | `SCRIPT_ACTION_UNAVAILABLE`, the run ends |
| A retry cannot prove an earlier write was not sent | `SCRIPT_ACTION_RETRY_UNSAFE`, the run ends |
| The script exhausts its Python time or memory limit | `PYTHON_ERROR` |

::: app.workflows.python_actions.PythonActionsConfig
    options:
      show_bases: false

`code.python.simple` runs a short script in the Monty sandbox, which has no
filesystem, no network and a small standard library. The script reads the bound
values as `args`, and its last expression is the step's `result`, which must be a
JSON value. It computes and nothing else, so it is `pure` and needs `code:execute`.

In the editor, a code step's script is written in a code editor: Python or
JavaScript highlighted in both themes, Tab and Shift+Tab to indent, Enter keeping
the indentation, brackets and quotes closed as they are typed, the bracket beside
the cursor boxed with its match, and the keys of the
bound `args` offered as `args["` or, in JavaScript, `args.` is typed. Esc, then
Tab, leaves the editor. **Test step** runs the script alone on what the steps
before it handed on.

`code.python.sandbox` runs full Python with packages and the run's files on the
organization's Docker (`sandboxd`) or OpenSandbox connection. It needs
`sandbox:execute`. The script finds its input files in `inputs`, writes files
to `outputs` and sets `result`. It is a
durable job: the first dispatch starts it in the background, and every later one
checks on it in the same session, so a restarted worker reconnects instead of
starting it again. No platform credential is ever staged into the sandbox, and
what the script can reach beyond its files is the host runtime's own
configuration - choose a runtime without network for untrusted work.

For OpenSandbox, leave **Runtime** empty to use the connection's default image,
or set it to an image name. The image needs `python3`, a POSIX shell and
standard tools such as `tail`, `nohup`, `find`, `wc`, `awk` and `stat`. The sandbox
user needs write access to `/workspace`. OpenSandbox gets up to 120 seconds
to become ready. A retry can create a session only if the previous attempt
recorded that it never submitted a create request. If creation may have been
submitted, retries only look up the original session.

| What happened | Result |
|---|---|
| The result is not JSON | `PYTHON_OUTPUT_NOT_JSON` |
| The script raised or ran past a limit | `PYTHON_ERROR` |
| The job ran past `timeout_seconds` | `PYTHON_SANDBOX_TIMEOUT`, the session purged |
| No usable Docker or OpenSandbox connection | `SANDBOX_UNAVAILABLE` |
| It wrote more than 20 files or 100 MB, or printed more than 10 MB | `PYTHON_OUTPUT_TOO_LARGE`, measured in the sandbox before anything is fetched, and the session purged |
| The Docker host answered but could not start the sandbox - a workspace directory it cannot write, an image that would not build | `SANDBOX_START_FAILED` with a safe diagnosis; raw host output stays in the host's logs, retried |
| The host could not be reached or the OpenSandbox session could not be recovered | `SANDBOX_UNREACHABLE`, retried |

::: app.workflows.nodes.code_python_simple._handler.PythonSimpleConfig

::: app.workflows.nodes.code_python_sandbox._handler.PythonSandboxConfig

::: app.workflows.nodes.code_python_sandbox._handler.PythonSandboxOutput

## JavaScript { #javascript }

`code.javascript.sandbox` runs JavaScript on Node as the same durable job, on the
organization's Docker or OpenSandbox connection. It needs `sandbox:execute`.
The script is the body of an async function. It reads the bound values as
`args`, its input files in
`inputs`, writes files to `outputs`, may `await`, and what it `return`s is the
step's `result` - `null` when it returns nothing. `require` loads Node's own
modules and whatever the runtime has installed. For OpenSandbox, use the
connection's default image or select an image with Node.js (`node`). The
same POSIX tools and writable `/workspace` are required.

Its failures are the Python sandbox's, named for JavaScript: a thrown error is
`JAVASCRIPT_ERROR`, a result that is no JSON value - a function, a `BigInt` -
is `JAVASCRIPT_OUTPUT_NOT_JSON`, and the timeout and the output bounds are
`JAVASCRIPT_SANDBOX_TIMEOUT` and `JAVASCRIPT_OUTPUT_TOO_LARGE`.

::: app.workflows.nodes.code_javascript_sandbox._handler.JavaScriptSandboxConfig

::: app.workflows.nodes.code_javascript_sandbox._handler.JavaScriptSandboxOutput

## workflow.run { #workflow-run }

**Run a workflow.** Runs another workflow's published version, one that starts
from **Called by a workflow**, with the bound `input`, as this run acts. The step
waits for the called run to end and hands on its `output`, or fails with
`CALLED_WORKFLOW_FAILED` and the called run's error; with **Wait for it to finish**
off, it hands on the started run at once. The called run is linked to the step and
to this run's chain. A call into a workflow already running further up the chain
fails with `WORKFLOW_CALL_LOOP`, and one deeper than five calls with
`WORKFLOW_CALL_TOO_DEEP`. A test run of the draft calls the published workflow for
real.

::: app.workflows.nodes.workflow_run._handler.WorkflowRunConfig

::: app.workflows.nodes.workflow_run._handler.WorkflowRunOutput

## Adding a node { #adding-a-node }

A node is a package under `backend/app/workflows/nodes/`: `__init__.py`
registers a `NodeDefinition`, `_handler.py` implements it, and `README.md`
explains why it exists. `load_builtins` imports the package.
`tests/test_workflow_node_layout.py` enforces the layout. A handler returns
`Completed`, `Waiting`, `Failed` or `Uncertain` and never raises. It reads the
run it executes for from `app.services.workflow_execution.context.current()`.

A typed node declares three Pydantic models: its config, set in the editor and
frozen at publish; its input, whose fields are what bindings fill; and its
output, which later steps bind to. `extra="forbid"` on each keeps a typo out of a
published graph. Choose `retry_guarantee` for what a repeat of the call would do:
`idempotent` when the handler makes a repeat harmless itself - a table write passes
`operation_key()` - `at_least_once` when a repeat is acceptable, and `none` when it
is not. A node that reads or writes a resource declares `check_resources`, which
publishing runs against the author and every run against its principal.

The console draws a node from its definition, with its icon and tint in
`frontend/src/components/workflows/node-visuals.ts`. Test the handler directly for
its refusals, and drive it once through `tests/integration/workflow_run_support.py`
so its config, bindings and output are proved in a real run.

::: app.workflows.contracts.definition.NodeDefinition
