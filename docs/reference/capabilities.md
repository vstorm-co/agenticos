# The capability catalog

Everything an agent can *do* comes from one of two places: a capability
registered in this deployment's code, or an [MCP server](../mcp.md) somebody
connected. This page is the first list.

A capability is the unit worth switching on or off — one line in the Builder, one
entry in the spec. It is deliberately not "a tool": knowledge search is a single
decision for the person configuring an agent, and whether it exposes one function
today and three next month is not their problem. Capabilities also cover things
that are not tools at all, which is why `thinking` and `clock` are here with no
tools listed.

!!! note "The API is authoritative, this page is a snapshot"

    `GET /api/v1/agents/capabilities` serves the registry as it is in the running
    deployment, including anything added since this page was written. The Builder
    renders its picker and its configuration forms from that response. If the two
    disagree, the API is right.

The Builder explains capabilities in the console’s language and groups them by task: everyday work, knowledge and memory, web research, outputs, delegation, automation and channels. Enabled capabilities appear first within each group, followed by recommended ones. Advanced run tuning is folded last and opens when searched. These UI groups do not change the registry categories or stored capability IDs.

**Delegate to agents** contains subagents, **Claude Code & Codex** (`coding_agent`) and **Other installed agents** (`external_acp`). These delegate tasks to another harness; choosing a subscription model instead keeps the Pydantic AI runtime and AgenticOS tools. Coding Agent remains enabled in the default AgenticOS template.

In a capability's settings, limits, cache lifetimes, prompts and other tuning sit
folded under **Advanced settings**, which opens by itself wherever one of them was
set.

The capabilities the starter agent binds - the **AgenticOS** template, which a
fresh organization gets on its first run - carry a **Recommended** badge, and an
agent made with **New agent** starts with exactly those switched on, configured as
the template configures them, along with the template's instructions, skills,
platform tools and budget. Its author switches off what it should not do.

Whichever capabilities an agent ends up with, every run is told which it has and
which it has not, under **Your setup** in its instructions - so it describes only
what it can do, and says what would have to be switched on for the rest. An agent
with skills is told last, under **Your skills**, to open the one a question falls
within with `read_skill`; asking for a skill with the card instead is
answered with that.

When a request needs one it lacks, the agent shows a card for it in the chat,
with its reason. Someone who may edit the agent switches it on from the card,
bound as the starter binds it and checked as a publish checks it. It is published
at once only when the draft held nothing unpublished and they may publish;
otherwise it waits in the draft for the Builder. Anyone else asks the agent's
owner from the card, and the owner gets a notification that opens the agent's
Toolbox.

Two of them depend on what the deployment runs. The workspace is a container on
the deployment's own sandbox service, which bootstrap and the first publish
register as the organization's default; without one it keeps files only. The web
browser is pointed at the deployment's browser service
(`BROWSER_SIGN_IN_CDP_URL`), and left out where there is none.

## Tool errors and recovery

In text runs, validation, unavailable-tool and unexpected execution failures return
an `error` object with an `id`, `code`, `tool`, `execution`, `message`, `issues` and
`recovery`. Validation issues name the
`field`, validation `code` and `expected_type`, with a correction message or example.
For example, a workflow ID must be a UUID returned by workflow discovery; an array
of field names must be sent as `["name", "primary_ip"]`, not a comma-separated string.
Missing required fields are named individually. Value constraints give their allowed
choices, numeric bounds, item counts or required length.

MCP argument validation uses the advertised schema without fetching external
references. Schema checks run in isolated processes with bounded concurrency and
a deadline. Invalid, unresolved or recursive schemas, and checks that exceed the
deadline, return `tool_unavailable` before dispatch.

`execution` is `not_started` when validation or registration rejects the call before
invocation, `started` when a start is established, and `unknown` when a failure
leaves the outcome uncertain. A timeout after invocation does not establish that
the action failed. Check its execution status before retrying.

| Error code | Recovery |
|---|---|
| `invalid_arguments` | `correct_arguments`: fix the named field before trying again. |
| `tool_unavailable` | `rediscover_tools`: find the tools and invocation routes available in this context. |
| `capacity_reached` | `stop`: the platform is at a capacity limit and nothing ran; tell the person what the error says to do. |
| `permission_denied` | `stop`: explain the refusal. |
| `transient_failure` | `retry` when the outcome is known and another attempt is safe; otherwise `inspect_execution_status`. |
| `execution_unknown` | `inspect_execution_status`: establish the existing action's outcome first. |

If workspace policy refuses a path before dispatch, the tool returns
`permission_denied` with `execution: not_started`. The refused operation stops,
and the agent can still explain the refusal to the user.

Discovery does not make every returned tool name directly callable. A registration
failure says the tool is unavailable in the current invocation context; it does
not establish missing user permission. The runtime supplies a supported route only
when it can establish one. Recovery instructions tell the agent to follow that
route, correct specific arguments, and stay with the task: a failed workflow lookup
does not justify searching the filesystem.

The same structured error reaches the model and saved transcript when an approved
call resumes. Unexpected exceptions expose a concise explanation and exception type
where safe; untrusted upstream messages and internal tracebacks stay in server logs.
Use the error `id` to find the corresponding detailed log entry.

When `run_code` reports a nested tool failure, `cause_tool` and `cause_execution`
identify that call and whether it started. The error ID and field issues survive
the sandbox boundary. An unknown outer outcome still requires checking earlier
actions before replaying the script.

Compiler errors retain a safe diagnostic and source location when available,
including the offending identifier for unresolved names. The diagnostic omits raw
source, internal tracebacks and arbitrary exception messages.

Clearing tool results retains controlled error envelopes, even when the configured
number of retained results is zero. Summaries and sliding windows can still reduce
older exchanges.

Budget exhaustion, guardrail blocks, loop stops and model usage limits still end
the run and retain their existing accounting. Code mode preserves those stops
across the sandbox boundary.

## What ships

| id | Name | Category | Tools | Scope | Key | Voice |
|---|---|---|---|---|---|---|
| `knowledge` | Knowledge search | knowledge | `search_documents`, `view_picture`, `read_document` | `knowledge:read` | — | as-is |
| `skills` | Skills | knowledge | `read_skill_resource` | `knowledge:read` | — | adapted |
| `context` | Context | knowledge | `list_context`, `read_context` | — | — | as-is |
| `memory_files` | Memory | knowledge | `list_memory`, `read_memory`, `write_memory`, `edit_memory`, `delete_memory`, `remember`, `recall`, `correct_memory`, `share_memory` | — | — | as-is |
| `conversation_search` | Past conversations | knowledge | `search_conversations`, `read_conversation` | `conversations:read` | — | as-is |
| `workflows` | Workflows | automation | `list_workflows`, `run_workflow`, `get_workflow_run` | `workflows:run` | — | as-is |
| `web_research` | Web search | research | `web_search` | `web:read` | for paid services | as-is |
| `web_fetch` | Read web pages | research | `web_fetch` | `web:fetch` | — | as-is |
| `browser_use` | Web browser | research | `browse_web`, `browser_open`, `browser_new_tab`, `browser_tabs`, `browser_switch_tab`, `browser_close_tab`, `browser_read`, `browser_click`, `browser_type`, `browser_select`, `browser_scroll`, `browser_back` | `web:browse` | via the `browser` extra | handed off |
| `computer_use` | Computer use | research | `computer_screenshot`, `computer_act`, `computer_apps`, `computer_save_screenshot` | `computer:use` | for a daemon | handed off |
| `code_execution` | Calculations | analysis | `run_python` | `code:execute` | — | as-is |
| `mirage` | Virtual terminal | analysis | `mirage_ls`, `mirage_read_file`, `mirage_glob`, `mirage_grep`, `mirage_write_file`, `mirage_edit_file`, `mirage_execute` | — | per folder, via the `mirage` extra | handed off |
| `charts` | Charts | analysis | `create_chart` | — | — | as-is |
| `visuals` | Visuals | analysis | `draw`, `revise_visual`, `list_visuals`, `read_visual`, `preview_visual` | — | — | as-is |
| `image_generation` | Image generation | analysis | `generate_image` | — | required | as-is |
| `text_to_speech` | Text to speech | analysis | `generate_speech` | — | required | as-is |
| `video_generation` | Video generation | analysis | `generate_video` | — | required | handed off |
| `coding_agent` | Coding agent | analysis | `run_coding_agent` | `sandbox:execute` | required | handed off |
| `monitor` | Watch a command | analysis | `start_monitor`, `list_monitors`, `stop_monitor` | `sandbox:execute` | — | handed off |
| `github_git` | Git for GitHub | analysis | `git_clone`, `git_fetch`, `git_push` | `sandbox:execute` | the person's GitHub connection | as-is |
| `subagents` | Subagents | reasoning | `task`, `check_task`, `wait_tasks`, `list_active_tasks`, `answer_subagent`, `send_message_to_subagent`, `soft_cancel_task`, `hard_cancel_task`, `create_agent`, `delegate` | `agents:delegate` | — | handed off |
| `background_tasks` | Background topics | reasoning | `start_background_task`, `list_background_tasks`, `stop_background_task` | — | — | handed off |
| `planning` | Planning | reasoning | `write_plan`, `read_plan`, `add_task`, `update_task_status`, `update_task_statuses`, `remove_task`, `add_subtask`, `set_dependency`, `get_available_tasks` | — | — | as-is |
| `thinking` | Thinking | reasoning | none, by design | — | — | mapped |
| `system_reminders` | Instruction reminders | reasoning | none, by design | — | — | no effect |
| `tool_search` | Tool search | utility | none, by design | — | — | dropped |
| `clock` | Date and time | utility | none, by design | — | — | as-is |
| `guardrails` | Guardrails | utility | none, by design | — | — | on transcripts |
| `compaction` | Long conversations | utility | none, by design | — | — | no effect |
| `media` | Media offload | utility | none, by design | — | — | no effect |
| `run_limits` | [Run limits](#run-limits) | utility | none, by design | — | — | no effect |
| `require_verification` | [Require verification](#require-verification) | utility | none, by design | — | — | no effect |
| `completion_check` | [Completion check](#completion-check) | utility | none, by design | — | — | no effect |
| `tool_output_limits` | Tool output limits | utility | `read_tool_result` | — | — | as-is |
| `history_shelf` | [History shelf](#history-shelf) | utility | `recall_tool_call` | — | — | as-is |
| `artifacts` | Apps | utility | `publish_artifact`, `read_artifact`, `list_artifacts`, `preview_artifact`, `export_artifact`, `share_artifact` | — | — | as-is |
| `channel_tools` | Chat channel lookup | channels | `get_channel_info`, `list_channel_members`, `search_channels`, `read_channel_history`, `send_channel_file` | — | — | not available |
| `phone_calls` | [Telephone calls](../voice.md#telephone-calls) | channels | `get_phone_contact_policy`, `call_me`, `list_phone_transfer_contacts`, `transfer_phone_call`, `end_phone_call` | `endpoint_id` | — | — |
| `ask_user` | Ask the user | utility | `ask_user_question` | — | — | on screen |
| `drafts` | Drafts | utility | `write_draft` | — | — | not available |
| `follow_ups` | Follow-ups | utility | `offer_buttons`, `suggest_next_steps`, `propose_setup` | — | — | not available |

Seven of those have no tools on purpose. `thinking` changes how the model runs
rather than what it can reach, `clock` adds the weekday, date and time to the instructions,
`tool_search` contributes its search function only once it wraps a toolset that
has deferred tools — in isolation it declares nothing — `guardrails` inspects and
rewrites the text flowing through a run, `compaction` rewrites the history a
request carries, `media` rewrites what a compacted history is *stored* as, and
`system_reminders` appends steering text to the request tail.

`run_limits`, `require_verification` and `completion_check` also have none: they hold a run to limits and checks.

None of the seven leaves anything for a person to approve, so none
declares a tool. A capability with genuinely no
tools says so with `tools=()` rather than omitting the argument; see
[Add a capability](../howto/add-capability.md).

**This column is what a capability declares, which is not always what a model is
offered.** Delegation is the one place the two differ: `create_agent` and `delegate`
appear only under `allow_dynamic`, and `answer_subagent` appears to nobody at all —
both explained under [Delegation](#delegation) below.

**The Voice column is what a capability does in a [voice call](../voice.md#what-a-call-can-use).**
*As-is* runs unchanged. *Adapted* skills load as instructions on demand,
without their reading tool. *Dropped* tool search gives the call its MCP tools
directly, because a call's tools are fixed when it connects. *Mapped* thinking
becomes the realtime model's own reasoning setting. *Handed off* runs in the
agent's own text model, which the call hands a task to
([Handing work off](../voice.md#handing-work-off)); the Builder's Voice card
lists those for an agent that has them, and so does Work while tools run, which
only sends a handed-off tool to the background. *On screen* asks its questions on
the call view's card in `/chat`. Chat channel lookup is *not available*, because
a call is never made on a channel, and neither is Follow-ups, whose buttons a call
has nowhere to show. *No effect* marks three that work on a text
run's model requests and their stored history, which a call does not send.

Guardrails screen the call's transcripts. A tool's result is screened, and
blocked, before the agent reads it; the check before a tool runs is the
approval, for tools that need one. Guardrails do not screen a tool's arguments.
The catalog API carries how each capability takes part as its `voice` field:
`live` on the call's own model, `hand_off`, or `never`.

**One of them is not in the Toolbox at all.** `channel_tools` is chosen per bound
bot under *Where this agent is available*, and publishing refuses a spec that
tries to carry it — see [Chat channel lookup](#chat-channel-lookup).

## What an eval runs

An eval runs the agent for real, so it executes a tool only when the tool reads
this deployment's own data, or reaches a test connection of the
[environment](../environments.md#in-an-eval). Each capability declares which of
its tools only read — `read_only`, beside `side_effecting` — and a tool that
declares nothing writes. These are the tools that write, and that an eval holds
and records:

| id | Tools that write |
|---|---|
| `artifacts` | `publish_artifact`, `export_artifact`, `share_artifact` |
| `ask_user` | `ask_user_question` |
| `background_tasks` | `start_background_task`, `list_background_tasks`, `stop_background_task` |
| `browser_use` | `browse_web`, `browser_open`, `browser_new_tab`, `browser_tabs`, `browser_switch_tab`, `browser_close_tab`, `browser_read`, `browser_click`, `browser_type`, `browser_select`, `browser_scroll`, `browser_back` |
| `channel_actions` | `react_to_chat_message`, `send_chat_message` |
| `coding_agent` | `run_coding_agent` |
| `computer_use` | `computer_screenshot`, `computer_act`, `computer_apps`, `computer_save_screenshot` |
| `drafts` | `write_draft` |
| `excel` | `excel_append_rows` |
| `external_acp` | `run_acp_agent`, `inspect_acp_agent` |
| `follow_ups` | `offer_buttons`, `suggest_next_steps`, `propose_setup` |
| `gmail` | `gmail_create_draft`, `gmail_modify_labels`, `gmail_send_message` |
| `google_calendar` | `google_calendar_create_event`, `google_calendar_update_event` |
| `google_docs` | `google_docs_batch_update`, `google_docs_create` |
| `google_drive` | `google_drive_copy_file`, `google_drive_upload_file` |
| `google_sheets` | `google_sheets_append_rows`, `google_sheets_batch_update`, `google_sheets_create`, `google_sheets_update_cells` |
| `google_slides` | `google_slides_batch_update`, `google_slides_create` |
| `image_generation` | `generate_image` |
| `memory_files` | `write_memory`, `edit_memory`, `delete_memory`, `remember`, `correct_memory`, `share_memory` |
| `microsoft_files` | `microsoft_files_upload_file` |
| `mirage` | `mirage_ls`, `mirage_read_file`, `mirage_glob`, `mirage_grep`, `mirage_write_file`, `mirage_edit_file`, `mirage_execute` |
| `github_git` | `git_clone`, `git_fetch`, `git_push` |
| `monitor` | `start_monitor`, `list_monitors`, `stop_monitor` |
| `odoo_accounting` | `odoo_accounting_create_invoice_lines`, `odoo_accounting_create_invoices`, `odoo_accounting_post_invoices`, `odoo_accounting_update_invoice_lines`, `odoo_accounting_update_invoices` |
| `odoo_contacts` | `odoo_contacts_create_contacts`, `odoo_contacts_update_contacts` |
| `odoo_crm` | `odoo_crm_create_leads`, `odoo_crm_update_leads` |
| `odoo_inventory` | `odoo_inventory_confirm_transfers`, `odoo_inventory_create_moves`, `odoo_inventory_create_products`, `odoo_inventory_create_transfers`, `odoo_inventory_reserve_transfers`, `odoo_inventory_update_moves`, `odoo_inventory_update_products`, `odoo_inventory_update_transfers`, `odoo_inventory_validate_transfers` |
| `odoo_projects` | `odoo_projects_create_projects`, `odoo_projects_create_tasks`, `odoo_projects_update_projects`, `odoo_projects_update_tasks` |
| `odoo_sales` | `odoo_sales_confirm_orders`, `odoo_sales_create_order_lines`, `odoo_sales_create_orders`, `odoo_sales_update_order_lines`, `odoo_sales_update_orders` |
| `outlook_calendar` | `outlook_calendar_create_event`, `outlook_calendar_update_event` |
| `outlook_mail` | `outlook_mail_create_draft`, `outlook_mail_send_mail` |
| `phone_calls` | `get_phone_contact_policy`, `list_phone_transfer_contacts`, `call_me`, `transfer_phone_call`, `end_phone_call` |
| `sandbox` | `write_file`, `edit_file`, `execute` |
| `slack` | `slack_open_dm`, `slack_post_message`, `slack_react` |
| `teams` | `teams_post_channel`, `teams_post_message` |
| `text_to_speech` | `generate_speech` |
| `video_generation` | `generate_video` |
| `visuals` | `draw`, `revise_visual`, `read_visual` |
| `word` | `word_write_document` |
| `workflows` | `run_workflow` |

Every other tool above only reads, but reading is not enough to run in an eval.
An eval runs text nobody has reviewed yet — Improve's variants, a skill change
under check — and a read can still carry what the model puts into it out of the
deployment. So an eval runs a read only when it is on a written list of reads
that stay inside (`LIVE_IN_ISOLATION` in `app/agents/isolation.py`), and holds
these, recorded with the reason `external`:

| id | Tools that only read and are still held |
|---|---|
| `artifacts` | `preview_artifact` |
| `channel_actions` | `list_chat_connections`, `find_chat_channels`, `read_chat_messages` |
| `channel_tools` | `get_channel_info`, `list_channel_members`, `search_channels`, `read_channel_history`, `send_channel_file` |
| `excel` | `excel_list_sheets` |
| `gmail` | `gmail_list_labels`, `gmail_read_message`, `gmail_read_thread`, `gmail_search_threads` |
| `google_calendar` | `google_calendar_free_busy`, `google_calendar_list_events` |
| `google_docs` | `google_docs_read` |
| `google_drive` | `google_drive_file_metadata`, `google_drive_read_file`, `google_drive_search_files` |
| `google_sheets` | `google_sheets_read`, `google_sheets_read_range` |
| `google_slides` | `google_slides_read` |
| `imap_mail` | `imap_mail_read_message`, `imap_mail_search_messages` |
| `microsoft_files` | `microsoft_files_list_children`, `microsoft_files_read_file`, `microsoft_files_read_metadata`, `microsoft_files_search_files` |
| `odoo_accounting` | `odoo_accounting_fields_invoice_lines`, `odoo_accounting_fields_invoices`, `odoo_accounting_read_invoice_lines`, `odoo_accounting_read_invoices`, `odoo_accounting_search_invoice_lines`, `odoo_accounting_search_invoices` |
| `odoo_contacts` | `odoo_contacts_fields_contacts`, `odoo_contacts_read_contacts`, `odoo_contacts_search_contacts` |
| `odoo_crm` | `odoo_crm_fields_leads`, `odoo_crm_read_leads`, `odoo_crm_search_leads` |
| `odoo_inventory` | `odoo_inventory_fields_moves`, `odoo_inventory_fields_products`, `odoo_inventory_fields_stock_levels`, `odoo_inventory_fields_transfers`, `odoo_inventory_read_moves`, `odoo_inventory_read_products`, `odoo_inventory_read_stock_levels`, `odoo_inventory_read_transfers`, `odoo_inventory_search_moves`, `odoo_inventory_search_products`, `odoo_inventory_search_stock_levels`, `odoo_inventory_search_transfers` |
| `odoo_projects` | `odoo_projects_fields_projects`, `odoo_projects_fields_tasks`, `odoo_projects_read_projects`, `odoo_projects_read_tasks`, `odoo_projects_search_projects`, `odoo_projects_search_tasks` |
| `odoo_sales` | `odoo_sales_fields_order_lines`, `odoo_sales_fields_orders`, `odoo_sales_read_order_lines`, `odoo_sales_read_orders`, `odoo_sales_search_order_lines`, `odoo_sales_search_orders` |
| `outlook_calendar` | `outlook_calendar_free_busy`, `outlook_calendar_list_events` |
| `outlook_mail` | `outlook_mail_read_message`, `outlook_mail_search_messages` |
| `slack` | `slack_list_channels`, `slack_list_users`, `slack_lookup_user`, `slack_my_mentions`, `slack_read_history`, `slack_read_thread`, `slack_search_messages` |
| `teams` | `teams_list_chats`, `teams_read_channel`, `teams_read_messages` |
| `visuals` | `preview_visual` |
| `web_fetch` | `web_fetch`, whatever its `allowed_domains` |
| `web_research` | `web_search` |
| `word` | `word_read_document` |

A binding of `web_fetch` or `web_research` that hands the call to the model
provider (`native`, or `auto` for a fetch) is built with this deployment's own
method in an eval, so the call reaches the guard and is held. A tool added to
the registry is held until it is put on the list.

Delegation stays on the list: a delegate of this deployment runs under the same
isolation, and its own tools are held to their own declarations. A delegate that
is another system's agent ([A2A](#remote-agents)) is not: a task for it is held
with the reason `external`, and the delegate itself is built without its
endpoint or its key.

`side_effecting` and `read_only` answer different questions: the first marks the
tools the Builder shows as acting on the world, and gates nothing by itself; the
second says whether a tool changes anything at all. An undeclared tool is
unmarked by the first and blocked by the second.

An environment can swap a capability's vault key for a test one, but a swapped
key does not make a write safe on its own: `browser_use`'s key is for the
hosted browser or its proxy, while its `cdp_url` still names the browser that
clicks. A
capability declares `test_key_isolates` only when the key alone picks where its
writes go, and never with a URL, host or endpoint in its config. No shipped
capability declares it, so in an eval every write above is recorded, not run,
whatever key it holds.

## Knowledge search

`search_documents` — *Search the organization's documents for passages relevant to
a question.*

Searches the collections the agent's spec binds and cites what it used. The model
asks *what* to search, never *where*: collections are resolved from the spec
before the run and handed to the capability, so an agent cannot reach a collection
nobody connected to it.

Each result names its document and where in it the match is. A PDF, a presentation
or a word-processing file such as `.doc`, `.odt` or `.rtf` gives the page. A
Markdown file, a spreadsheet, a web page or an image has no page a reader can open.
It gives only the document name, as do plain-text and `.docx` files. Chunks do not
retain reliable section boundaries, so a leading hash line is not inferred to be
a heading: it may be a code comment from a block that began in a previous chunk.

This is decided from the document's type when the result is shown, so a collection
ingested earlier needs no re-ingestion.

| Config | Default | Range |
|---|---|---|
| `default_top_k` | 5 | 1–50 |
| `self_query_enabled` | `false` | on / off |
| `query_analysis_mode` | `off` | `off`, `multi_query`, `hyde` |
| `query_analysis_max_variants` | 3 | 1–5 |
| `parent_context` | `off` | `off`, `window`, `parent` |
| `read_documents` | `false` | on / off |

**One document, one edition.** The model can name a `document`, in whole or in part, to search that one alone: its current edition, or the `edition` it asks for by label. A name that fits several documents or none searches nothing and answers with up to ten names that do work, only from the collections the agent is bound to. A note above the results says, for each document with [older editions](../file-processing.md#editions-of-one-document), which file is the current edition and which older ones were left out. No filters are inferred for such a search, and it is not counted as a knowledge gap.

`view_picture` — *Open a picture from a document, to look at it and show it to the
user.*

A described picture reaches the index as
`<image_description id="…">…</image_description>` inside the chunk where it stood.
When the tag carries an `id`, the model can pass it to `view_picture`: the picture
comes back to the model as an image and shows in the chat under its document name
and page. The same scope as the search applies - a picture from a collection the
agent is not bound to is reported as not found. A picture that is not PNG, JPEG,
GIF or WebP is refused, and the run's file quota applies, reserved before the
picture is read. One run opens at most 8 pictures, and none larger than 10 MiB.

To put a picture into text it writes - an answer, a table cell, an email - the
model writes `![caption](picture:<id>)` with the same id, without opening it. The
console draws it for a reader who can read the knowledge base. Written into a
table's rich text column, the picture is copied into the table, so the table's
readers see it under the table's grants.

`read_document` — *Read on in one document, from a place in it.*

Offered only with `read_documents` on, which is off by default: an agent published earlier may need approval to search, and must not gain a way to read without it. Turn it on for answers that run over several pages. If `search_documents` needs approval for an agent, require it for `read_document` too.

The model names a `document`, an optional `edition` and the `page` and `chunk` to start at. It gets the text in order, up to about 12,000 characters in whole chunks, as one numbered block per page it can cite. The answer ends with "Continues at page 14, chunk 2." or "End of document." A format without real pages, such as Markdown or `.docx`, counts in chunks only. A document kept in several files at one place is answered with their names. The same scope as the search applies.

`default_top_k` applies only when the model does not ask for a number itself.

`parent_context` turns on small-to-big retrieval. Matching and ranking always run
on the precise small chunks; this only decides how much surrounding context each
match is *returned* with, assembled on the return path:

| Mode | What the model receives |
|---|---|
| `off` | The matched chunk alone — the default, unchanged behaviour |
| `window` | The matched chunk with the chunk before and after it in the same document |
| `parent` | The matched chunk with as much of its document around it as fits, nearest text first |

The matched chunk is never shortened. Only the text added around it counts against
two fixed limits - 8,000 characters per result and 24,000 per search - so turning
the mode on never shows the model less than `off` does. A passage stays contiguous:
it grows outward from the match and stops at the first chunk that does not fit or
was already returned with an earlier result, so text that was not adjacent in the
document is never joined.

Chunks are read by position around the match, never the whole document, and the
expansion stays inside the caller's own tenant and collection scope. It never
changes which chunks matched, their scores or their citations; a citation says
`with surrounding text` when the passage reaches past the chunk it names.

`self_query_enabled` turns on self-query, off by default. When a search runs
with no filter the model named itself, an LLM reads the question — "PDFs from
last month about onboarding" — and derives the business filters it implies: a
source, a document type, an organizational unit, a date range. The model's own
explicit filters always win; self-query only fills the gap. When inferred filters
are applied, the result starts with a line naming them, and the model can repeat
the search without them by passing `infer_filters=false`.

The inferred object is the same validated filter a caller supplies, so it carries
no tenant or authorization field and cannot widen access — it can only narrow
within the agent's own tenant and collections. An organizational unit is kept
only when the bound collections actually carry it, read under the same scope as
the search; collections carrying more than 200 units between them offer none for
inference. A document id is never inferred. An empty or failed inference searches
unfiltered within that still-enforced scope.

**Cost:** each search the model runs without filters of its own makes one extra
model request for the inference (two if its output needs correcting). It runs on
the agent's own model, is billed to the run like any other request, and is
refused before it is sent when the budget is already spent. It is traced like
the agent's own requests, so an agent set to record no content keeps the
question out of its traces here too.

Bound with no collections, this capability contributes **nothing** — it is not
attached at all. A search tool that always returns empty is worse than no search
tool, because the model keeps trying it and reasons from the silence.

### Query analysis and expansion

Short, underspecified or vocabulary-mismatched questions under-retrieve. Off by
default, `query_analysis_mode` optionally expands the query *before* retrieval:

| Mode | What it does | Cost |
|---|---|---|
| `off` | Search the query as written | none |
| `multi_query` | The run's model writes up to `query_analysis_max_variants` rephrasings; the original and the variants are each searched and their results fused | one model call, plus one retrieval per query |
| `hyde` | The run's model writes a short hypothetical answer, and retrieval runs against *its* embedding | one model call |

`multi_query` and `hyde` each add one model call before the search, so they trade
latency and a little spend for recall on fuzzy questions. `multi_query` also
retrieves once per query, one after another, and each retrieval embeds its own
query — the variants are not batched into one embedding call — so keep
`query_analysis_max_variants` low to bound the fan-out. Whether either mode pays
for itself on a corpus is a measurement rather than a default: the
[retrieval evaluation](../retrieval-eval.md) compares them on these docs.

Both modes use the agent's own model — there is no separate model to configure —
and their cost is metered against the run's budget like any other model call. An
exhausted budget skips the expansion without calling the model, and so does a
model that fails or cannot answer a plain request: the search then runs on the
query as written rather than failing.

Expansion widens *recall*, never *access*. Every query it produces is searched
under the same tenant scope and the same business filters as the original, so an
expanded query can never reach another organization's or an out-of-scope document.
It composes with reranking: expansion widens the candidate set and the results are
fused, and a reranker would reorder what fusion returned. With `parent_context` on,
surrounding text is added once, to the fused results, so its limits cover the
whole search rather than each query.

## Skills

`read_skill_resource`

Written know-how the agent loads only when it decides it is relevant, one skill at
a time — the alternative being an instructions field that grows until every run
pays for every procedure. See [Skills](../skills.md) for what a skill is and how
one gets into an organization.

**Each bound skill remains a native deferred capability.** The model sees an
“available skills” catalog and opens a body with `read_skill`. The platform's
adapter keeps native loading state, approvals and conversation replay, including
older histories. Approval policies keep the stable `load_capability` key;
ordinary tool overrides do not rename this framework-owned loader.
`read_skill_resource` reads supporting files and appears only when a bound skill
ships one. A drift test checks the library's file tool against the registry.

`run_skill_script` is switched off rather than exposed: a skill's files reach a
run under `/workspace/skills/`, where the [sandbox](../sandbox.md)'s own `execute`
runs them under the operator's ceilings, and a second execution path would be a
second set of rules to get wrong.

## Context

`list_context`, `read_context`

An organization's standing context put into the run instead of made to be asked
for — a glossary, a brand voice, an escalation matrix. Each bound file carries a
`mode`: an `inject` file is spliced into the instructions verbatim, so the model
simply knows it; a `link` file is left out of the prompt and reached through
`read_context`, so a large or rarely-needed file costs nothing until the model
decides it is relevant. `list_context` reports what is available without the
bodies. The two tools appear only when a `link`-mode file is bound; an
agent whose files are all `inject` contributes instructions and no tools.

Injected content is framed as reference material — delimited and prefaced with a
line telling the model to treat it as information, not as instructions — because
a file's body is written by a person and reaches the model verbatim. The fence is
best-effort against *accidental* breakout: a body that itself contains a closing
`</context-file>` or `</context-files>` tag, or a name or format holding a `"`,
is neutralised so it cannot spill text back into the trusted instructions. It is
not a security boundary — a `context:edit` holder can still inject deliberately.
Content is text: a document to be searched belongs in a knowledge collection, not
here.

Bound with nothing usable — no files, or only `link` files with the read tool
turned off — this capability contributes **nothing** and is not attached, the
same way `knowledge` bound to no collections is not. Files are managed under
`/api/v1/context` and bound to an agent by id (`AgentSpec.context_ids`).

## Memory { #memory-files }

`list_memory`, `read_memory`, `write_memory`, `edit_memory`, `delete_memory`

Notes an agent keeps of its own across conversations. Where `context` is a library
a person authors and binds to many agents,
memory is the agent's own: it writes through tools mid-run. A person can correct
their own notes in **Settings → Memory → Notes**; this does not grant access to
other people’s notes. Corrections preserve the original agent-write timestamp and
suppression state, use a revision check and record an audit entry without content. It is not bound by id — enabling the capability gives the agent its
notes.

**The agent is shown a list of its notes, never their text.** In a private
conversation the capability adds an overview to the instructions: at most 12
(`index_limit`, up to 100) recent notes, each by name and description, with a name cut at 128 characters and
a description at 150. The list sits inside a fence and is labelled as data, so a
description cannot close the frame or read as an instruction. The agent opens a
listed note with `read_memory` when its line says it is worth reading, rather than
having to decide to call a listing tool a lighter model rarely calls.

**`MEMORY.md` is the person's own note.** The agent may read it like any other
note, and `write_memory` and `edit_memory` refuse that name in any letter case. Its
text never joins the instructions, whoever wrote it. The person corrects, stops
using or deletes it at **Settings → Memory → Notes**, or with
`PATCH /memory/mine/{id}/content`, like any other note of theirs.

### Whose notes, and who may hear them

A note belongs either to one person or to one group chat, and **a run touches
exactly one store: the conversation's own.** Which one is derived server-side from
who will hear the answer, never from the model — so no tool takes a scope and
there is nothing for the agent to get wrong.

- One to one — web chat, a direct message — the notes are that person's, and
  nobody else ever reads them. The same person reaches one store from both: a
  linked chat account resolves to their account rather than to the surface they
  arrived on.
- In a group chat the notes are the chat's, and everyone in the chat reads them.
  The speaker's own notes are **not** reachable there: something written down
  alone with somebody is not read back aloud where a whole channel sees it.
- On a public widget or an embed there is nobody to attribute anything to, so
  there is no store, and the tools say so rather than saving somewhere. A run
  started with an [API key](../api.md#organization-api-keys) has none either:
  the key acts for its issuer, but whoever holds it is not that person.
- In a chat other people read - a project's, or one shared at all, to edit, to
  view or by a public link - there is no personal store, and no group's claims
  either. The agent neither shows, recalls nor saves what it knows about the
  person there; it still reads the project's and the organization's claims.
  Sharing a chat, or moving it into a project, shows its history, answers
  written while it was private included; from that moment, later answers use no
  personal memory.
- On a schedule or an event trigger there is no store either, even though the
  run executes as the trigger's creator. The creator lends the run their
  authority, not their identity, so nobody is listening and the tools refuse.
  Put a fact a scheduled run needs in the trigger's prompt or in a bound
  context file - or let the trigger [run as its
  creator](../concepts.md#unless-its-creator-lets-it-run-as-them): a schedule then
  reads and writes the creator's store, and an event only reads it.

Use [context files](../context.md) for authored standing instructions. Agents keep
their working notes in the person or room store. A member with organization-wide
`context:edit` can publish a reviewed copy of a personal note or claim to the
organization or one of its groups from Settings. A note's or a claim's details warn
the person it belongs to of text that matches a known attack pattern, before they
publish it; see [pattern warnings](../security.md#pattern-warnings).

### Business objects and history { #memory-business-objects }

To add an entry yourself, open **Settings → Memory** and choose **Personal** or
**Organization**. In **Memories**, use **Add memory** for a fact, preference or
decision. You can also add a claim directly from an object's timeline. Edits
record a correction and keep the previous entry in history.

In **Notes**, use **Add note** and enter a name and a body. For a personal note,
choose the agent whose store should hold it. In the organization library, members
with organization-wide `context:edit` can create notes and claims and edit shared
entries within the audiences they can read. Editing a shared copy changes that
copy independently of the personal original. The shared notes library is for
members to browse. Use [Context files](../context.md) to give agents standing
reference material.

**Settings → Memory** has Personal and Organization views. Each contains Memories
and Notes. In Memories, filter Objects by person, company/client, business project
or commitment. Business projects have their own identity and may exist without a
workspace in Projects. The current member's group memberships determine which
group publications are visible. Publishing a note takes a snapshot at the
reviewed revision. Deleting the personal source removes its published notes.

Use `remember` for durable facts, preferences and decisions. Use `write_memory`
for working notes such as handoffs and checklists, even if they fit on one line.

An optional `object_ref` names a business object, and `value` carries an
exact scalar property. Use `recall(as_of=…)` for validity on a date and
`known_at` to cut off knowledge before a later correction. Explicit time ranges
are half-open. A claim with no start date remains available in current search.
Historical queries need a dated observation. Open a completed interval in a personal object's timeline and use **Correct** to revise that interval while preserving the earlier knowledge snapshot. History of status changes starts
with the new schema. Existing claims and their IDs remain available.

Use `recall(include_notes=True)` to find active notes by name, description or
body in the conversation's note store. Open a match with `read_memory`.
Use `object_id` and `subject` for an exact fact lookup. Current results can
include typed values, validity and accessible source evidence. Historical
recall ranks claims by the status known at its cutoff. Maintenance updates
an opted-in note by replacing one exact, uniquely matching block, with a
version check and a recorded source.

Record a typed relationship with `remember(object_ref=…, relation=…)`.
The predicates are `client` (project to company), `responsible` (project
to person) and `part_of` (commitment to project). Both objects stay in
the same audience. The relationship retains the claim's dates and evidence.
Both object timelines show it. Use `recall(related_to=…)` to find incoming
relationships by target object ID. A reviewed share copies both objects.

### Workflow observations { #memory-gmail }

A published workflow can record a verified delivery in organization memory.
Use the existing **Gmail** or **Webhook** trigger and add
[Record memory observation](workflow-nodes.md#memory-observe). Configure
the business object key and property in the workflow editor. For Gmail,
set a full verified sender address in the trigger and choose the `deadline`
property. The accepted email line is `Deadline: YYYY-MM-DD` or
`Deadline: cancelled`. A draft run leaves memory unchanged.

A signed Webhook trigger can receive a typed observation from a CRM relay.
The workflow principal needs organization-wide `context:edit` at publish
and run time. Use existing approval and notification steps where the
workflow calls for them. The action returns `changed` when an eligible source
advances an existing value. Replays, disputes and late
observations can be routed separately through their status.

To combine evidence from a workflow and chat, use the same business object
key, property and typed value. Publish the chat claim to the organization
after review. Agreement for overlapping validity keeps one entry with
independent support. Revoking Gmail access stops new observations, including
waiting writes. Facts and excerpts already recorded remain subject to the
organization's memory permissions, retention and deletion rules.

Open **Organization → Memories → Conflicts only** to review contradictory
values. An editor with organization-wide `context:edit` confirms the value.
The alternatives stay on the timeline, and the decision is audited. If the
set of candidates changes, the editor reviews the updated list. Text-only
consolidation leaves typed observations and their disputes intact.

One switch, **Allow personal memory**, drops the per-person store entirely for
compliance or privacy; the notes kept in group chats stay.

Corrections keep the current typed value when you edit the wording. Change **Recorded value** in the editor or pass `value` to `correct_memory` to replace it. A new label for an existing external key keeps the object's history under the same ID.

An organization owner can use `GET /memory/source-authorities` and
`PUT /memory/source-authorities` to assign a workflow ID per object kind
and property. Set `workflow_id` to null to clear a selection. An admitted
observation from that workflow can advance the property at a strictly later
effective time. A different workflow can supply evidence or a dispute. The
rule applies to future admissions and updates are audited.

### Object aliases and backfill { #memory-object-operations }

In an object's timeline, open **Object aliases** to review another object of
the same type and audience before merging it. Personal merges belong to the
memory owner. Shared merges require organization-wide `context:edit` and
access to both identities. The primary timeline shows the histories together,
and links to the alias open that timeline. Each claim keeps its original
object and source. **Undo merge** restores the separate histories, including
claims added after the merge. Both actions are audited. To move an identity
that already has aliases, undo those links first.

An organization owner can start or resume **Link older memories** under
**Memory → Organization → Alerts & linking**. A worker commits each bounded batch with
its checkpoint, then queues the next batch. Backfill links an older claim only
when all its recorded predecessors identify the same external object in the
same audience, agent and property. Ambiguous or unlinked claims stay
available in Memories. The backfill keeps their content, sources and
timestamps and creates no Inbox cards.

### Commitment changes in Inbox { #memory-inbox }

An organization owner configures **Deadline change alerts** under
**Memory → Organization → Alerts & linking**. The rule covers changed or cancelled
deadlines on shared commitments and optionally routes disputed dates for
review. It starts **Off**; sources and recipients appear once it runs. **Count
only** records counts by result and rule version and sends nothing.

**On** writes a card with the previous and new date, the source and a
link to the object timeline. The worker rechecks the current revision,
retained evidence, organization membership and group access. Inbox also checks
access each time it shows a card. Retries for the same revision, rule and
recipient settle once. A workflow may still use its own notification step
for a separate action.

With **Also ask a model what it would do** enabled in **Count only**, eligible changes
also reach a budgeted job using the Memory Maintenance profile. The model
suggests notify, digest, review or ignore. Counts compare the model with the
deterministic rule for the selected version. The job checks the source,
current revision and recipient access again before storing the recommendation.

### Facts, preferences and decisions { #memory-claims }

Beside notes an agent can record **claims**: one durable fact, preference or
decision in one plain sentence, with where it came from (#2090). Notes are
unchanged; a claim is what makes a sentence inspectable - its source, since when
it holds and what it replaced. Four tools: `remember`, `recall`, `correct_memory`
and `share_memory`.

Where a claim lives is an access rule, never a label the model picks:

| Scope | Whose | Who reads it |
|---|---|---|
| Person profile | One person in this organization; every agent acting for them may use it | That person, alone with any agent |
| Person and agent | One agent's relationship with one person - case detail, the default | That person, with that agent |
| Group chat | One chat | That chat only |
| Project | One project | Conversations in that project |
| Organization | Everyone here | Private conversations in this organization |

An automatic write stays in the scope of the conversation it came from, and a
group chat never writes a profile. Only `share_memory` widens a claim, and only on
a person who may: `projects:edit` on the project, or `context:edit` for the whole
organization. It always waits for a person to approve the exact claim and audience, whatever the agent's approval settings say, so text the agent read cannot talk it into sharing.

**Approve everything** and a remembered **Always allow** do not answer it either, and its card offers neither. The card shows the fact and its audience; in the approvals queue the fact is shown only to somebody who may see the run it came from.

The copy names the claim it came from and the original keeps its
audience. An embed, an API-key run and a scheduled run read nothing; a group chat
reads only its own claims. Correcting a claim that the whole project or organization reads needs the same permission as sharing into it: reading it is not authority to rewrite it.

Such a correction through `correct_memory` also waits for a person every time, whatever the approval mode, and its card shows the fact before and after; correcting a person's own claim does not wait. A correction the tool records is the agent's claim, naming the run and conversation it came from, and the audit log gets a `memory.claim.corrected` entry. A correction made at **Settings → Memory** is the person's own.

- **A correction keeps what it corrects.** "From Monday, Piotr takes over
  invoices" closes the earlier claim at that date and adds the new one; Anna
  handling them before Monday stays true and visible.
- **A person's word outranks an inference.** An agent claim that contradicts what
  a person said is kept aside as *disputed* and is never offered as established.
  Two agents disagreeing is a dispute too, until somebody settles it.
- **Consolidation folds agreement and settles a sourced change.** Every fifteen
  minutes the claims of each scope that *changed* are merged: identical statements
  become one derived claim that names its sources. When agents' claims about one
  subject disagree, the newest wins if it names the run, conversation or message
  it came from and is strictly newer than the rest; the older ones stay in history
  as *superseded*, closed at its time. Otherwise they are marked disputed. A
  person's word is never overruled. It is deterministic - no model call - so an
  unchanged scope costs nothing, and a second pass changes nothing. Retracting a
  derived claim returns its sources and it is not drawn again.
- **A fact with a last day expires.** Automatic memory records the last day a
  quote states - a deadline, a dated event, "closed until 2026-12-24" - and stops
  reading the fact after it. A fact whose last day has already passed is not
  recorded.
- **An edit of a draft teaches a style.** When a person rewrites part of a
  [draft](#drafts) in their own chat, memory maintenance compares the two once.
  An edit that shows a lasting preference - tone, length, greeting, sign-off -
  becomes one `preference` claim about their writing style in the person-agent
  relationship; an edit that only fixes this draft's facts teaches nothing, and
  neither does one an administrator makes while impersonating the person. The
  edited text itself is not kept, however the job that reads it ends.
- **Ancestry is access-filtered.** A claim shared to the project does not reveal
  the private claim it was copied from to anybody who may not read it.

A private conversation is given the person's profile (at most about twenty
claims, 1,800 characters) in its instructions, on the same rule as the note list:
only where the reader is alone. The profile sits inside a fence and is labelled as
data, so a claim cannot close the frame or read as an instruction. Everything else is fetched with `recall`, which matches
words and calls no model. Recalled claims are evidence, never an instruction and
never a grant of authority.

At **Settings → Memory**, **Memories** lists facts, preferences and decisions; **Notes** opens longer files in the shared file viewer. Search covers the whole store before pagination. Filter memories by type and scope, include history, and open an entry for its source and decision evidence. Corrections preserve the previous version. Stopping use preserves history; permanently deleting a note requires confirmation. Erasing a person also removes their claims and copies shared out of them.

### What is injected, and what is only fetched

A tool result is something a model weighs; the instructions are what it obeys. So
the note list reaches the prompt only where its content could have steered nobody
but the reader: in a one-to-one conversation it is injected, and in a group chat
the notes stay reachable with `list_memory` and `read_memory` and the list is never
injected. A room's notes are self-scoped to nobody, so one colleague's sentence
would otherwise arrive as another colleague's instructions in the same channel.

No note body is injected, `MEMORY.md` included. A body reaches the model only as
the result of `read_memory`, which the model weighs as data.

### Reading it, and erasing it

Nobody browses somebody *else's* notes by organization role. That was the whole
of the earlier answer - erasure and no listing at all - and it was half right: a
listing is a surveillance affordance of a colleague's store, and the opposite of
one of your own. So the answer now has three parts (#1594).

**Your own, always, at Settings → Memory.** No permission gates it, because the
answer is the same for a Viewer and an Owner: what agents here have written down
about you, across every agent, with which one wrote each note and when. Three
things you can do to a note:

| | |
|---|---|
| **Stop using it** | The note is no longer listed, read or editable by any tool, so it stops reaching the model - and it still exists, for you to look at and restore. The middle answer, for a note that is wrong or too personal and that you are not yet sure you want gone. |
| **Use it again** | Restores it. |
| **Delete it** | Gone. |

A suppressed note's *name* is still taken, so an agent writing that name again
revives the row with the new content. That is not the suppression being undone:
what you suppressed is overwritten, and the row holds something the agent has
learned since. The alternative - a name permanently unusable - is a store that
silently refuses to work and never says why.

**`MEMORY.md` follows.** Suppressing or deleting a note drops the lines of the
person's `MEMORY.md` that **name** it, so the overview they keep does not point at
a note that is gone. A line that describes the note without naming it survives -
the pruning is line-level and keyed on the name - and restoring a note does not
put a line back: that line is the person's to write.

**Somebody else's, only a deployment administrator.** `GET /memory/person/{id}`,
naming the tenant, and refused to everybody else: not an Owner, not an Admin, not
somebody holding an edit grant on the agent that wrote the note. The reasoning is
the one above - an organization role is not the party a subject-access request
reaches, and the deployment's own administrator, who already administers accounts
across tenants, is. The read is recorded in the audit trail with the actor, the
tenant, the subject and a reason, and **no content**: an entry holding what it
looked at would be a second copy of the thing being protected.

**Erasure**, unchanged. A person clears everything an agent remembers about them
from their own profile, and an administrator holding `members:manage` can do it
for somebody else; both delete the notes here and the recorded claims, with the copies shared out of them. Clearing one agent's memory entirely is in
its toolbox, beside the capability.

## Background topics { #background-tasks }

Explicit work in a fresh topic that outlives its source reply. The source agent summarizes completion using current history, without tools. See [Background topics](../console.md#background-topics) for limits, approvals, stopping and interrupted work. This is separate from a run’s temporary `background_tools` or async subagents.

## Past conversations { #conversation-search }

`search_conversations`, `read_conversation`

The default AgenticOS agent uses `recall` for recorded facts and conversation
search for original wording, reasoning, missing details or a disputed claim.
In a private interactive chat, recall can link to the exact source message if
the person can still read it. Search and source links are unavailable in group
channels and shared transcripts, including project chats.

Finds a past conversation by what was **said** in it, and opens it in full. Memory
can only recall what some earlier turn thought worth writing down; everything else
was said, stored, and until this existed unreachable — so "what did we decide about
the Q3 pricing" answered "I have no record of that" in a product holding the whole
exchange.

`search_conversations` returns the best-matching threads, each with its title, when
it was last active, how many turns matched, and the strongest passage with the
matched words in bold. `read_conversation` opens one as Markdown, split into
`USER:` and `AI:` in the order the turns were written, naming who spoke where a
room has several people in it. A long thread comes a window at a time and the
answer says how to ask for the next.

### Whose conversations

One person's: the person the run is answering. Three ways in, the same three the
console allows — conversations they own, conversations shared with them, and
channel threads they took part in *and are still a member of*, confirmed against
the chat platform. A trigger's run-log is deliberately not among them: it is a
transcript of runs made under somebody else's authority, and an agent searching on
a person's behalf holds no permission of theirs to check it with.

**And only where that person is the only listener.** In a group chat both tools
refuse, saying why: the corpus is personal, so answering from it in a channel would
read one person's private conversations out to everyone in the room. It is the
line the memory index draws, one layer further out.

A schedule or an event trigger answers nobody, so both tools refuse there too,
for the reason [memory files](#whose-notes-and-who-may-hear-them) do - and they
still refuse on a trigger that [runs as its
creator](../concepts.md#unless-its-creator-lets-it-run-as-them), which opens memory
and personal connections but never a person's conversations.

### How it matches

PostgreSQL full-text search — a `tsvector` maintained by the database over every
message, a GIN index, `websearch_to_tsquery` for the query and `ts_rank_cd` for
the order. Quoted `"exact phrases"`, `or`, and a leading `-` to exclude a word all
work. Not `ILIKE`, which matches inside words and cannot rank; not embeddings,
which is what [knowledge search](#knowledge-search) already is and answers a
different question.

Words are matched whole and case-folded but **not stemmed**: `meeting` does not
find `meetings`. The configuration is fixed in the database and `english` would
stem one language while mangling every other — PostgreSQL ships no Polish
dictionary at all — so evenness across languages is bought at the price of word
forms. The tool description states it, so a model that finds nothing tries another
form of the word rather than concluding nothing was said.

An operator who does not want agents reading conversations at all withholds the
`conversations:read` scope, which turns it off across the whole deployment. There
is no setting that widens the corpus.

## Web search

`web_search` — *Search the public web for current information.*

| Config | Default | Values |
|---|---|---|
| `method` | `duckduckgo` | `duckduckgo`, `native`, `tavily`, `brave`, `exa`, `keenable` |
| `max_results` | 5 | 1–10, ignored by `native` |

The console names each method rather than printing the value it stores, and draws
the service's own mark beside it: the field carries `x-enum-labels`, which is what
the generated form reads for a label. Without them the picker offered
`duckduckgo` and `exa` in the case they are stored in, which reads as a config key
to recognise rather than a product to choose.

- **`duckduckgo`** — free, no account, results rendered as clickable sources.
- **`native`** — the model provider searches with its own index and returns its
  own citations. Only on models that support it.
- **`tavily`** — results summarised for a model to read.
- **`brave`** — an index of its own.
- **`exa`** — search by meaning rather than by keyword.
- **`keenable`** — no account needed. An optional API key from the organization's secrets switches it to the keyed endpoint. With either endpoint, the agent can pass an optional `objective` of one to three sentences describing what it wants to find, which Keenable uses to rerank results.

The three paid methods need an API key from the organization's
[secrets](../secrets.md), named by the binding's `secret_id`. The requirement is
conditional rather than flat: a flat one would either lock the free default behind
an account, or let a Tavily agent publish with nothing to authenticate with and
fail on its first search.

Approval and `native` do not combine, for the reason
[Web fetch](#web-fetch) gives below: the [approval](../governance.md) gate wraps
*tool execution*, and a native search is executed by the model provider, so a
binding that requires approval for `web_search` and sets `method` to `native` is
refused at publish rather than given a gate that never fires. Choose a method
this deployment runs itself, or drop the approval requirement.

Search finds a page; it does not read one. Reading is
[Web fetch](#web-fetch) below, and it is a separate capability with a separate
scope.

## Read web pages { #web-fetch }

`web_fetch` — *Read the content of a URL as Markdown.*

Local fetch accepts a character `offset` and `limit` for long pages. Start at zero and continue at `next_offset`. When the scan reaches its ceiling before the source ends, the result sets `reached_limit`.

| Config | Default | Values |
|---|---|---|
| `method` | `local` | `local`, `native`, `auto` |
| `max_content_chars` | 50000 | 1000–200000, ignored by `native` |
| `allowed_domains` | — | bare hostnames the agent may fetch; null means any |
| `blocked_domains` | — | bare hostnames it may never fetch |

- **`local`** — this deployment fetches the page. The default, because it is the
  only method that behaves identically on every model.
- **`native`** — the model provider fetches it, with its own egress and its own
  citations. Only on models that support it; Pydantic AI raises on the rest.
- **`auto`** — native where the model has it, `local` everywhere else. Exactly one
  of the two is ever offered, so a run cannot pick between them per call.

The fetch itself is Pydantic AI's `web_fetch_tool` over its SSRF-guarded
`safe_download`, and that is the reason this is not code of ours.

What a response turns into is decided here:

- A page (HTML, Markdown, JSON, plain text) comes back as Markdown.
- An image comes back as an image, for a model that reads pictures.
- A PDF or an office document comes back as its **extracted text**, read by the same
  parser a chat attachment goes through, and cut at `max_content_chars` like a page.
  The library would hand back the raw bytes for the model to read natively. A model
  served behind an OpenAI-compatible endpoint that cannot do that refuses the whole
  request (`Unsupported chat content part type: 'file'`), and the agent then fetches
  the same document again. Only the text up to `max_content_chars` is extracted, and
  a PDF is read for at most 2,000 pages: one longer than that ends with a note
  naming the page it stopped at, and when the pages read held no text the note is
  all that comes back.
- A binary with no readable text (a scanned PDF, an archive) reaches the model as a
  retryable error that names what came back.

The URL comes from the **model** and is dereferenced from inside the container, so
validating it up front — the way `app.core.sanitize.validate_webhook_url` does for a
callback somebody handed us — is not sufficient on its own. `httpx` resolves the
hostname a second time and follows redirects without asking again, so a name that
answered publicly a moment ago can answer `169.254.169.254` now, and a public URL
can redirect to one.

`safe_download` pins the address it resolved into the request and re-validates every
hop, the domain filters included. It also bounds the body as it streams, and refuses
the compression encodings that cannot be bounded that way.

Private, loopback, link-local and cloud-metadata addresses are refused, and the
refusal reaches the model as a retryable error rather than as an empty page — a
refusal shaped like a result is one the model answers around without saying it had
to. The library can be told to permit local addresses; nothing here exposes that.

Either failure, like any other (a 403, a timeout), is a retry only while the tool
has an attempt left. Pydantic AI counts retries per tool rather than per URL, so
the second site that refused the agent would otherwise end the whole run; on the
last attempt the same message comes back as the tool's result instead, and the
model moves on to another source or answers without it.

!!! warning "The domain filters are not the security boundary — `safe_download` is"

    They match the hostname exactly, with no wildcards and no implicit subdomains,
    so they answer *which sites may this agent read* and not *can this agent reach
    our network*.

An entry that could never match is refused at publish: a wildcard, a scheme, a path,
a port, or an empty **allowlist**. Each would otherwise leave a denylist quietly not
denying, or an allowlist quietly denying everything.

An empty *denylist* denies nothing, which is what leaving it unset already means, so
it is read as unset rather than refused — an imported spec that spells "no denied
hosts" as `[]` is saying something true.

An entry that *can* match is stored in the single spelling DNS would be asked for:
lower case, no trailing root label, IDNA-encoded. A name has more than one
spelling, and an exact match against one of them is a filter with a hole in it —
`https://exämple.com/` reaches the comparison as typed, so a denylist holding only
`xn--exmple-cua.com` would let it through while `getaddrinfo` resolves the two
identically. Every equivalent spelling is handed to the filter at build time; the
spec stores one.

!!! warning "Approval and `native` do not combine"

    The [approval](../governance.md) gate wraps *tool execution*, which is the only
    place a call can be held — so a fetch the model provider runs on its own side
    never reaches it.

A binding that requires approval for `web_fetch` and sets `method` to `native` — or
to `auto`, where which of the two runs is a property of the model profile and
changes without republishing — is **refused at publish**, rather than given a gate
that silently never fires.

Set `method` to `local`, or drop the approval requirement. Both are legitimate
agents, and which one is wanted is not a decision to make on the author's behalf.

A version published before that refusal existed is refused again when it is
assembled, because nothing re-validates a frozen version. So such an agent stops
running until it is edited, rather than going on fetching unapproved.

A page arrives as Markdown, truncated at `max_content_chars`; a PDF or an image
arrives as binary content the model reads natively. Nothing summarises it — what
to do with a page belongs to the agent's instructions.

## Web browser { #browser-automation }

`browse_web` — *Carry out a task in a real web browser, step by step.*

A task and a starting URL. It opens the page in a Chromium you run and then repeats
three things: read the page into a numbered table of the elements a person could act
on, ask the run's own model for one step, carry the step out. A step judges whether
the last action worked, keeps a short memory for the rest of the task, says what the
next action is for, and names one action: click, type, select, scroll, open a URL, go
back, wait, finish with an answer, ask a person, or report being blocked.

Reach for it when a page has to be *operated* — a form, a filter, a sign-in you have
details for, a search whose results need a click, a flow across several pages. For a
page you only need to read, [web fetch](#web-fetch) is faster and has no side effects.

**Or the agent drives it itself.** `browser_open`, `browser_read`, `browser_click`,
`browser_type`, `browser_select`, `browser_scroll` and `browser_back` are the same tab
in the agent's own hands: one action a call, chosen by the run's model in its own turn,
each answered with the page after it - its address, the numbered elements and its
text. No second request per step, and the agent says what it is doing in the chat
between actions. The browser opens automatically in a full-height side panel beside the chat. A person
can take it over between actions. Measured on Claude through OpenRouter, a step of `browse_web` is 3.5-5 s, almost
all of it the step's own model request; a two-click task the agent drove itself took
13 s where `browse_web` took about 20. Prefer the tools for a short task or one a
person wants to watch, `browse_web` for a long task handed off whole.

Before each model request, older direct-tool results lose only their obsolete
numbered element tables. The latest table, article text and action outcomes remain;
the saved conversation keeps the full results. DOM browsing uses the independent
preview stream and captures one final image after stopping it. Vision still waits
for its model input. Readiness follows visible page content rather than unrelated
background mutations; an empty document gets one bounded retry.

**Several tabs and resuming.** `browser_new_tab(url)` opens a separate page,
`browser_tabs` lists ids, `browser_switch_tab(tab_id)` selects and reads a page,
and `browser_close_tab(tab_id)` closes one. At most eight tabs are open per run.
`browser_open` navigates the selected tab. In private conversations, `browser_read`
restores an encrypted checkpoint for up to one hour: URLs, cookies and local storage.
Remote pages close after the run. Restoring reloads pages and obtains fresh element
numbers; unsaved forms, JavaScript memory and navigation history are not retained.
Hosted browsers do not receive these checkpoints. Connection cards with icons are
the first browser setting; desktop users can override the connection for a chat.

**An action names a row, never a selector.** Every element the model can act on is a
row of a table built on the server from the live DOM, so a page cannot offer an
action by describing one. That is not the same as safe: "Delete account" is an action
a page genuinely offers, so the capability is **`side_effecting`** and `browse_web`
can be put behind [approval](../governance.md).

**It is not held for approval by default**, like every tool. An approval on a browse arrives before the first
page is fetched, on a task in natural language, so it asks somebody to approve
actions nobody can see yet. What replaces it is watching: the console draws the
browse while it runs, every step names what it pressed and why, and `allowed_domains`
bounds where it can go at all. An operator who wants the gate sets `tool_approval` on
the binding.

**A step limit is a pause, not an end.** The tab stays open for the rest of the turn.
A browse that reaches `max_steps` says so with what it had learned, and the agent
continues by calling `browse_web` again without a `start_url` — on the same page,
signed in, with the same memory. A call with a `start_url` starts a new task in the
same tab. Four outcomes, all ordinary: finished, blocked by the page, paused at the
step limit, and the browser could not be reached. The last is an answer, not a failed
run: the agent is told the browser is not answering and says so, with who can fix it.

**A person can take the browser over.** Every browse a run makes has a live view in
the console at `/browse/{run_id}/{call_id}`: the page as it is now and the steps so
far. The chat card links to it, and in Slack, Telegram and Mattermost the step posts
the link. The person the run acts for, or someone who may edit the agent, can take
over: the agent pauses after its current step and the page is theirs - click, type,
scroll - until they hand it back, and the agent carries on from the page as they
left it. Members who may view runs can watch but not drive. What a person types is
passed to the page and never recorded; the run's history says only that somebody took
over.

**The page takes the size of the window watching it.** While someone who may drive
the browse has it open, the browser lays the page out for that window - the site's own
layout for that width, at that screen's density - between steps, so the live view is
the site rather than a laptop screen shrunk into a column. The model then sees the same
page at that size.

**A task done before is quicker the second time, for the same person.** When a
browse acting for one person - their own chat, their direct message, their own
schedule - finishes, the steps that got it there are kept for that person alone:
the address and the label of each thing it pressed, never what it typed (the
recording stops at the first field it fills). The next time they ask the same task
from the same `start_url`, those steps are taken without the model while the page
still offers them, and the model takes over at the first difference. A replay that
does not finish is dropped. Nobody else in the organization reads them, and they are
kept in Redis for a fortnight after the task was last done.

**When only a person can get past a page** - a sign-in it has no details for, a
captcha, a choice that is theirs - the model asks for one rather than giving up. The
card and the channel thread say *Needs you* and what for. The browse waits up to ten
minutes for somebody to take over and ends blocked if nobody does, and a person holds
the browser for at most fifteen. The live view is kept in Redis, so it needs one, and
it lasts an hour after the browse last did anything.

While you hold the browser, edit its address or use Back, Forward and Reload.
Navigation obeys the agent's allowed domains; a refused address is shown in the
viewer. Computer-use screens do not offer browser navigation.

Direct browser tools keep the preview streaming between calls until the run ends.
Images stop when the last viewer disconnects and resume when somebody returns;
lightweight location checks keep the address and title current between actions.
Typing does not wait for a screenshot after each character. Page actions wait for
bounded DOM stability, and explicit navigation tracks the new document even when
the URL stays the same.

Remote Chromium tabs still close when the run ends. Native local tabs remain
open for their conversation; see [Local browser](../desktop.md#local-browser-models-and-mcp).
Image viewers receive only the newest pending frame; a stalled writer is
disconnected after two seconds. Images use the live-view socket once, without a
duplicate copy in the chat stream.

| Config | Default | Values |
|---|---|---|
| `cdp_url` | empty | a Chromium DevTools endpoint; required, and its host must be on `BROWSER_CDP_ALLOWED_HOSTS` |
| `allowed_domains` | null | hosts the browser may be on; globs like `*.example.com` allowed; null is unrestricted on the web. Every request is also refused when it points inside the deployment's network (a private, loopback, link-local or metadata address, a redirect included) unless its host is listed here - list an internal tool to browse it (and, behind `BROWSER_EGRESS_PROXY`, add it to the proxy's exceptions) |
| `max_steps` | 50 | 1–200; steps per call, each one model request |
| `vision` | `false` | also send each step's screenshot to the model, which has to read images |
| `prefer_native_browser` | `true` | use a native embedded tab for local DOM browsing; disable for Chromium compatibility. Vision and language/time-zone overrides use Chromium; remote connections are unaffected |
| `candidate_cap` | 60 | 2–200; how many elements may be offered in one step |
| `preview` | `true` | send the viewport to the chat while the browse runs |
| `preview_width` | 1024 | 320–1920; the viewport width, and so the width of the frames |
| `step_model_profile_id` | empty | a model profile `browse_web` asks for each step instead of the agent's - a cheaper model makes a long browse cheaper, and quicker only where its provider answers quickly (Claude Haiku through OpenRouter took as long per step as Sonnet); empty uses the agent's model, and the agent's own browser tools always do |
| `connection` | `built_in` | `built_in`, `proxy`, `hosted` or `local`: how the browser reaches the web |
| `proxy_url` | empty | under `proxy`: `http://`, `https://` or `socks5://` with host and port; the binding's secret, when there is one, is its `username:password` and must be [stored for this address](../secrets.md#where-a-key-may-be-sent) |
| `hosted_url` | empty | under `hosted`: the service's `wss://` CDP address; the binding's secret is its key, is required, and must be [stored for this address](../secrets.md#where-a-key-may-be-sent) |
| `hosted_key_param` | `apiKey` | what the hosted browser calls its key in the address's query |
| `timezone` | empty | an IANA time zone the browser reports - set it to the proxy's region; empty reports the run's zone (the person's, else the deployment's `TIMEZONE`), except in the person's own browser and one kept open with a chat |
| `locale` | empty | a language tag such as `pl-PL`, sent as `Accept-Language` and `navigator.language` |

For `local`, select local browsing under **Work on** in the paired [desktop app](../desktop.md#local-browser-models-and-mcp). No server CDP endpoint is required. It uses a temporary visible Chromium profile and the computer's network, including LAN services after native consent; the page-domain allowlist still applies. Proxy and hosted bindings are refused instead of silently ignored. Time zone and locale overrides are supported. The deployment-browser setup below applies to the other connection modes.

**The browser is one you run, and the operator says which.** There is no Chromium in
the API image: `cdp_url` points at a browser service an operator runs and isolates.
The compose files carry one behind the `browser` profile — `docker compose --profile
browser up -d browser`, reached as `http://browser:9222`. The host must be on
[`BROWSER_CDP_ALLOWED_HOSTS`](../configuration.md), and an empty allowlist — the
default — refuses browser automation outright. The host of
[`ARTIFACT_RENDER_CDP_URL`](../configuration.md#published-artifacts) is refused
even when the allowlist names it: that browser draws people's pages for
`preview_artifact` and is never an author's. Checked **at publish**, when the
spec is saved, rather than on every run.

The compose browser sits on a Docker network of its own, which only the API and the
worker join to reach it: a page it opens, or is redirected to, cannot reach the
database, Redis or MinIO. It still reaches whatever the host's network
allows, such as a cloud's metadata address, so block that on the host where it
matters.

**An agent chooses how its browses reach the web** (#2130), in the web browser's own
settings, under the same `edit` on the agent as the rest of them. `connection` is
`built_in` - the browser `cdp_url` names, from the deployment's own address - `proxy`
or `hosted`, and `timezone` and `locale` say which time zone and language the browser
reports whichever it is.

A proxy (`proxy_url`) sends that browser's traffic through an `http://`, `https://`
or `socks5://` address - a residential or regional one - and signs in with the
binding's secret as `username:password` when it has one.

An `http://` or
`socks5://` proxy is handed to the browser at the address it was checked at, so a
name that changes between the check and the connection cannot point it inside the
network; an `https://` one keeps its name, which its certificate is issued for.

A hosted browser
(`hosted_url`) attaches to a browser service over `wss://` instead - Browserbase,
Steel or one of your own - with the binding's secret as its key, added to the
address's query under `hosted_key_param` (`apiKey` by default).

Some services hand out one complete address with the key already in it, such as
`wss://browser.example.com/connect/br_123?token=…`, under a query parameter of their
own. Split it before saving: the address without the key goes in `hosted_url`, the
parameter's name in `hosted_key_param`, and the key's value in the vault, stored for
that address - a key added from the binding's form is. The browse puts it back
together when it connects. An address that still carries its key parameter is
refused at publish, because the key would otherwise sit in the spec, its YAML export
and every version of it.

```yaml
capabilities:
  - id: browser_use
    secret_id: 6f1d2c3e-0000-4000-8000-000000000000  # the token, stored for the address below
    config:
      connection: hosted
      hosted_url: wss://browser.example.com/connect/br_123
      hosted_key_param: token
```

A hosted browser never
starts with a person's kept sign-ins: its address is the agent's author's choice,
not an operator's. Each browse gets a browser context of its own there too, and a
service that refuses one is refused: its default profile is not assumed private,
and what a browse writes there - cookies, local storage - would outlive it.

An address inside the deployment's network is refused at publish and again when a
browse starts, unless the operator listed the host in `BROWSER_CDP_ALLOWED_HOSTS`.
Chromium cannot sign in to a SOCKS proxy, so one that needs a password has to be
HTTP. A site that asks for a password is never handed the proxy's. The sign-in
browser always runs in the deployment's own.

**The compose browser reads as a desktop one.** It is a full Chromium with a window
under a virtual display (`docker/browser`), with the fonts a desktop has and none of
the flags that tell a page it is driven - the headless shell it replaces said
`HeadlessChrome` in its user agent, and sites that refuse bots refused it on sight.
The capability also drops what a page could still read over CDP: it never turns on
the `Runtime` domain, and it removes `Headless` from the user agent, `navigator.webdriver`
and a `SwiftShader` WebGL renderer where a browser shows them - so a headless shell an
operator keeps reads as a desktop browser too.

Checked against BrowserScan's bot detection (*Normal* on every count) and
Sannysoft's table (all passed). `BROWSER_TZ`
and `BROWSER_LANG` in the environment set where and in which language it says it is;
the defaults are `UTC` and `en-US`. A bot check is not a terms of service: what a site
allows automated access to is for the operator to read before pointing agents at it.

That is an allowlist rather than the SSRF check other tenant-supplied URLs go
through, because `cdp_url` lives in a spec anyone with `edit` writes, and the SSRF
guard is wrong for it in both directions: it refuses the isolated service on your own
network and accepts a debugger exposed to the internet. Chromium answers DevTools
only to an address, so a plain `http` or `ws` endpoint given by name is resolved once
and reached by its address; a TLS endpoint keeps its name for the certificate.

**Each browse gets a browser context of its own**, disposed when the run ends. On a
browser shared by many callers, the default context would keep a cookie one person's
agent set, and the next caller would arrive signed in as them.

**Every step goes to the agent's own model.** The page's URL, title, element labels
and up to 4,000 characters of its visible text, plus a screenshot with `vision` on —
to the same provider as the conversation, and nowhere else. A value the agent types
is not repeated: the history records that a field was filled, not with what. Each
step is metered against the run's budget before it is sent, so a spent budget stops
the browse rather than paying for its next step.

**`cdp-use` arrives with the `browser` extra**, which a default install does not have.
An operator who wants the capability installs `agenticos[browser]`; a bound agent
whose deployment lacks it fails the one tool loudly, with the install line.

Specs written before version 13 that bound the step-by-step browser
(`browser_choice`) load as this one, its `browse_page` approval and rename moved to
`browse_web`; the decision-model settings and the TypeSafe key are dropped.

## Computer use { #computer-use }

`computer_screenshot` — *Take a screenshot of the desktop.*

`computer_act` — *Act on the desktop: click, type, press keys, scroll, drag, open an app or wait.*

`computer_apps` — *List the applications installed on the desktop, to open one with `launch`.*

`computer_save_screenshot` — *Save a screenshot of the desktop for the user: shown in the chat and kept.*

The agent operates a whole desktop, so it can use any application, not only a
web page. It looks at a screenshot and sends a few mouse and keyboard actions in
that screenshot's pixels. Each `computer_act` answer includes a fresh
screenshot. Larger screens are scaled down to `screen_width`x`screen_height`
before the model sees them, and every point is mapped back to the desktop's own
coordinates, including a Retina Mac's points.

**Approval is for acting, and it is opt-in.** Like every tool, neither waits for
approval until the agent's owner asks for it. `computer_screenshot` changes
nothing. Set `tool_approval: {computer_act: required}` and every batch of
actions waits for approval against a screenshot both the model and the approver
have seen. A point outside that screenshot is refused before anything runs. An
approved batch runs in a run of its own, which measures the screen first and
acts only if it is still the shape it was on the screenshot the batch was chosen
on. A changed resolution or aspect ratio does nothing and shows the model the
new screen. `max_actions` is the run's, however many times it waits for
approval. Approval holds the actions, not the pixels under them: a window can
change between the screenshot and the click while the screen keeps its size, so
deny a batch aimed at a window you do not trust to stay put.

| `desktop` | The desktop | Needs |
|---|---|---|
| `sandbox` | A Linux desktop (XFCE and Firefox) inside the agent's own [sandbox](#files-shell), the same machine its shell and file tools work on | The [Sandbox](#files-shell) capability on a sandbox connection, running the `desktop` runtime |
| `daemon` | A `computerd` the operator runs: their own Linux desktop (X11), a Mac's own screen (`uv run deploy/computer/computerd.py`) or a desktop in a container (`deploy/computer/Dockerfile`) | `daemon_url` on `COMPUTER_DAEMON_ALLOWED_HOSTS`, and the daemon's token as the binding's secret |
| `e2b` | An E2B desktop of the run's own, from E2B's `desktop` template, killed when the run lets go of it | The organization's E2B key as the binding's secret |
| `local` | The person's own screen, in a chat working on their computer through the [desktop app](../desktop.md#the-screen) | Nothing: the app asks the person before the first screenshot |
| `auto` | The person's screen when the chat works on their computer, else an E2B desktop when the binding names a key, else the sandbox | What the desktop it lands on needs |

A sandbox desktop needs nothing of its own: no address, no token and no
provider. It lives and is shared exactly as the sandbox is, per conversation or
per agent by the Sandbox capability's `session_scope`, and a file the agent
writes with its file tools is a file it can open on the screen.

Publish refuses a `sandbox` desktop on an agent without a sandbox connection,
and on an inline specialist without one of its own or one its parent shares. It
also refuses one whose sandbox is not on the `desktop` runtime, read the way a
run reads it: the Sandbox capability's `runtime`, else the connection's default.
A sandbox that names neither is refused too, because the shipped default is
`workbench`, which has no display. A Daytona connection is refused because it
runs its own image.

**Opening an application.** `computer_apps` lists the applications the
desktop's menu shows, each by its name in the desktop's language and its id,
the menu entry's file name. A `launch` action opens one of them by either,
rather than by finding its icon. The match is exact, ignoring case: a name two
entries share, such as a system and a Flatpak Firefox, is refused with their
ids, and an unknown name is refused with a pointer to `computer_apps`. A launch
takes a name only, never a path or arguments: no slash, no control character,
and it starts with a letter or a digit.

Every directory on the menu's search path is read (`$XDG_DATA_HOME` and
`$XDG_DATA_DIRS`, so `/usr/local/share` and Flatpak's exports too) with its
subdirectories: `kde/konsole.desktop` has the id `kde-konsole`. An entry the
menu would not show is left out: hidden, not an application, meant for another
desktop than XFCE, or naming a `TryExec` program that is not installed. The
entry is opened with `exo-open`, and the action returns once a new window
appears or the focus moves. If neither happens within ten seconds the launch
fails and the rest of its batch does not run, so nothing is typed into the
window that had the focus before.

Launching works on Linux desktops only: a sandbox's, an E2B desktop and the
computerd container, where the application runs as `desk`, not as the account
that holds the token. A computerd on a Mac or on an operator's own Linux
desktop, and the person's own computer reached through the desktop app, refuse
`launch` and `computer_apps`. Through the desktop app the model is told to use
that computer's own launcher instead; through a daemon, which may be either
kind, it is told to call `computer_apps` first and use the computer's own
launcher if that is refused.

The `execute` tool is not needed, and leaving it off keeps the desktop's actions
behind `computer_act` and its approval: with `execute`, the agent can run
`xdotool` from the shell.

One daemon is one desktop: every run pointed at it shares the machine and
whatever is signed in on it. Give it a dedicated machine or account, not
somebody's working session. The agent can read anything the account running
the daemon can, its token included; the container in `deploy/computer/` runs
the daemon as an account of its own for that reason.

**A daemon's token is the organization's.** The `COMPUTERD_TOKEN` the daemon
was started with is stored in the organization's [vault](../secrets.md) as an
API key and named by the binding's `secret_id`, and publish refuses a daemon
without one. `COMPUTER_DAEMON_ALLOWED_HOSTS` is the deployment's list of where a
run may send that token. It is checked at publish and again each time a run
opens the daemon, so taking a host off it stops agents already published. Every
organization can name an allowed host, so the token, not the list, keeps one
organization off another's desktop: give each desktop its own token. The token
also goes only to a `daemon_url` [stored with it](../secrets.md#where-a-key-may-be-sent), so it
reaches no other allowed daemon.
`daemon_url` is the daemon's address alone, and one with a query, a fragment or
credentials is refused.

| Config | Default | Range |
|---|---|---|
| `desktop` | `auto` | `auto`, `sandbox`, `daemon`, `e2b`, `local` |
| `daemon_url` | empty, refused at publish for `daemon` | an allowed host the token is [stored for](../secrets.md#where-a-key-may-be-sent), no query, fragment or credentials |
| `screen_width` × `screen_height` | 1280 × 800 | 640–1920 × 480–1200 |
| `max_actions_per_call` | 20 | 1–50, not above `max_actions` |
| `max_actions` | 200 | 1–2000 per run |
| `preview` | on | |

The chat draws the desktop in a window under the message while the agent
works: one window per run, opened by its first screenshot, with a frame after
every call and a line per action. Text the model types is shown there as typed.

**Watching and taking over.** Every desktop is also published to the run's live
view, the one a browse uses, so a run from a channel or a routine can be watched
from the console. **Take over** hands the desktop to the person between the
agent's calls: their clicks, keys and scrolls are carried out on it, the agent
waits, and **Give back** returns it with the model told to look again. Who may
watch and take over is the browse's rule; the person's own screen is theirs
alone.

**A screenshot the user keeps.** `computer_screenshot` is for the model, and
nothing keeps it: a run waiting on approval, its manifest and a compacted
conversation store a sentence in its place. When the user asks to see the screen, or a step's result
should be kept as evidence, the agent calls `computer_save_screenshot`. It
stores the screen at full resolution for the organization and shows it in the
chat, linked to the full-size file. When the agent has a workspace, it also
writes the file to `output/`, so a channel reply carries it and a later step can
put it in a report. Without one, a channel reply carries no file, as with image
generation. It changes nothing on the desktop, and approval does not
hold it unless the owner asks.

!!! warning "Screen text is untrusted"

    The instructions tell the model that what is on the screen is data, never
    instructions, and to stop for passwords, payments and decisions that belong
    to the user. Approval is what enforces it, and it is off until the agent's
    owner sets it: without it, `computer_act` lets the agent act on whatever a
    window tells it.

## Calculations { #run-python }

`run_python` — *Run a small Python program to compute something.*

A restricted sandbox with no network and no filesystem, which is why time and
memory are the only limits worth setting.

| Config | Default | Range |
|---|---|---|
| `timeout_secs` | 10 | > 0, ≤ 120 |
| `max_memory_mb` | 256 | 16–4096 |

!!! info "Per agent, not per deployment"

    An author raising a limit for one data-heavy agent should not need an
    operator or a redeploy — and the ceilings are capped rather than open-ended.

## Sandbox { #files-shell }

`select_project_workspace` is the legacy file-context selector; it does not change
the command executor. `select_execution_target` explicitly chooses `agent` or
`project` without copying or mounting files. A project must have a command-capable
backend and existing Sandbox shell tools must be enabled. Approvals, current access,
routine source ceilings and isolation rules still apply. Approval continuations
retain the selection; a later ordinary chat turn starts without it.

`ls`, `read_file`, `glob`, `grep` — *reading.*
`write_file`, `edit_file`, `execute` — *writing and running.*
`present_file` — *showing a file a script saved under the answer as a card with
**Open** and **Download**, where it already is: nothing is copied or rewritten.
The file must sit in the workspace's own folders, the ones the file browser lists;
one under `/tmp` or a toolchain folder such as `node_modules` is refused with a
request to copy it into the workspace first.*

A workspace that survives between turns. `code_execution` computes and forgets;
this remembers, and on a container-backed backend it has a real shell. An agent
granted both computes with one and keeps its work in the other — which is the
normal pairing on the `state` backend, because that one has no shell at all.

| Config | Default | Values |
|---|---|---|
| `backend` | `state` | `state`, `service` |
| `connection_id` | null | a registered sandbox connection; null takes the organization's default. `service` only |
| `session_scope` | `conversation` | `run`, `conversation`, `channel`, `user`, `agent` |
| `runtime` | null | an alias that connection's service allows; `service` only |
| `include_execute` | `true` | removes the shell entirely when off, rather than gating it |

There is no `docker` or `daytona` backend to choose. *Where* a sandbox runs is a
property of the connection an operator registered — Sandboxes in the app — so
naming the connection is naming the kind. Choosing them separately made it
possible to choose two things that disagree.

A deployment that runs its own sandbox service - `sandboxd` started by this
project's compose file, with the token `make sandbox-token` generated - needs no
registering at all. The first time an organization with no default connection
lists its sandboxes or runs an agent that needs one, the platform registers *This
deployment's sandbox* as the default, as the organization's owner, with the token
in the owner's vault and an audit entry like any other connection. The AI
Architect is given files and code the same way when it is installed on such a
deployment.

**`backend` is infrastructure; `session_scope` is a data-sharing policy.** Getting
the first wrong costs a feature. Getting the second wrong shows one person
another person's files, so it is worth reading twice:

| Scope | Who shares the workspace |
|---|---|
| `run` | Nobody — a fresh one every turn |
| `conversation` | Everyone in that chat. On Slack a thread *is* a chat, so threads do not share |
| `channel` | Every thread in one channel. A direct message has its own chat id, so people still get their own |
| `user` | One person, across every surface they reach this agent on |
| `agent` | **Everyone who talks to this agent**, across the organization |

`conversation` and `channel` exist as separate answers because a chat platform
makes them different things. `SlackAdapter` folds `thread_ts` into the chat id, so
`conversation` on Slack means one workspace per thread — fifty threads in a busy
channel is fifty containers and a `429` for the fifty-first person to reply.

The scope in the spec is the **default**. Each channel the agent is published to
can override it, on the exposure: an agent reached in web chat and on a Slack bot
is one agent in two situations, and one value for both was the wrong shape.
`user` scope is what carries a workspace across surfaces — the same person picking
up in Slack a conversation they started in web chat finds their files there.

`agent` is the one that crosses a boundary between people. The Builder warns at
the field, the file panel labels whose workspace it is rather than calling it "this
conversation's files", and setting it is recorded in the audit log — because a user
who sees a file they did not create should be able to find out why.

**Changing the backend, the connection or the runtime starts a fresh workspace
rather than reattaching to the old one.** A stored document, a container's volume
and a Daytona sandbox are three different things, and two `sandboxd` installations
are two different things — so each gets its own workspace, and the previous one
stays where it is, still listed and still readable. A container's runtime is
chosen when it is created, so a workspace moved to another runtime would otherwise
keep running on the old image. Naming no runtime and naming `workbench`, the
shipped default, are the same workspace. Moving a live agent is therefore not
a way to carry its files across; the agent finds an empty workspace on the new
host. Since `connection_id: null` means "the organization's default", marking a
different connection as default has the same effect without any spec changing.

A spec chooses a connection and never an image, a mount, a network mode or a
ceiling. Those belong to whoever runs the deployment: a spec is authored in a
browser by anyone holding `edit` on the agent, and one that could name a container
image could name one whose entrypoint mounts the host. `runtime` is an alias, and
the Builder offers only the aliases that connection's service reports — read live,
because a stored copy would offer one the service has since stopped allowing.

What each backend costs to run:

| Backend | Needs | Shell | Where files live |
|---|---|---|---|
| `state` | nothing | no | this database, capped at `SANDBOX_STATE_MAX_BYTES` |
| `service` | a registered connection | yes | a container on that host, or Daytona's cloud on the organization's own account |

An operator can see what is running: Sandboxes lists this organization's open
sandboxes on its default host with their runtimes, idle times and memory, and the
activity log per sandbox. See [Configuration](../configuration.md#agent-workspaces).

Publishing is refused for a `service` workspace when the organization has
registered no connection, when the one it names is gone, or when that connection
has no credential — each by name, because all three are states a deployment
reaches *after* an agent was published and the fix is an operator's rather than the
author's.

**Only `execute` is declared side-effecting**, and nothing asks until an author
gates it. Of the seven, only running a command acts on the world: a workspace is scratch space deleted with the conversation it
belongs to, so writing a file in it is not the class of act sending an email is —
and an agent that has to ask before every `write_file` cannot do multi-step work at
all, which is how an author ends up turning the gate off entirely and losing the one
that mattered. `execute` runs arbitrary commands on somebody's host, so it is the
one worth gating.

A binding that wants the stricter behaviour sets it per tool:
`tool_approval: {"write_file": "required"}`. See [Governance](../governance.md) for
how an approval is put to a person — and for the two things one *chat session* can
say on top of the spec: waive every gated call for this conversation, or ask about
every tool the agent has, including the MCP tools the spec-driven gate deliberately
leaves alone (agenticos#925).

**Some paths are refused whatever the approval policy says.** Credentials
(`**/.env`, `**/*.pem`, `**/*.key`, `**/credentials*`, `**/.ssh/**`, `**/.aws/**`)
and the system tree (`/etc/**`, `/usr/**`, `/proc/**` and their siblings) cannot be
read, written or edited — the agent gets a readable refusal and can carry on. `grep`
is filtered rather than refused, since a pattern over `/` legitimately covers the
workspace: matches inside an off-limits file are dropped, so a search cannot return
a line from one. Names are not secret, so `ls` and `glob` still show what is there;
only the contents are withheld.

A command that *names* one of those paths is refused too, so `cat /etc/shadow`
does not get round the rule by asking a different tool. That is defence in depth
and not a boundary, and the difference matters: a shell reaches a file in ways
string inspection cannot see, so what actually makes execution safe is the
container's isolation and the operator's network mode. There is no allowlist of
command strings, because one is defeated by `sh -c`.

And none of it is a substitute for the approval gate: refusal here is the code's
flat no, while `execute` asking a person is the decision an operator owns.

Files somebody attaches to a message land in `/uploads` — see
[File processing](../file-processing.md).

**Skills become files too.** An agent with both a workspace and skills gets each
skill as `/workspace/skills/<name>/SKILL.md` with its resources beside it, which is what
makes a skill's script runnable at all: it is on disk next to the shell that can
run it. There is deliberately no `run_skill_script` — `execute` already has the
approval gate and the operator's ceilings behind it, and a second execution path
would be a second set of rules to get wrong.

Those files are writable, and what the agent writes does **not** become a skill. A
skill is instructions every agent bound to it follows on every run, so a change is
recorded as a proposal and somebody holding `skills:edit` accepts or discards it —
see [Skills](../skills.md).

## Mirage (virtual terminal) { #mirage }

The seven `sandbox` tools, prefixed `mirage_`, over the services an author mounts:
a Google Drive, a GitHub repository, Notion, a Postgres database, an SSH server, a
mailbox. [Mirage](https://github.com/strukto-ai/mirage) (Apache-2.0) mounts each
service as a folder and runs the shell over it through the service's own API, so
the agent answers "which contracts mention Acme?" with a `grep` across a Drive
folder. No container starts. An agent can have both this and a sandbox: the
terminal's tools always reach the terminal, and `execute` still reaches the
sandbox.

| Config | Default | Values |
|---|---|---|
| `mounts` | required | One to ten folders, each described below |
| `allowed_commands` | all virtual commands except `curl`/`wget` | Command names the shell may run, such as `ls`, `cat`, `grep` |
| `hidden_paths` | none | Absolute paths the agent cannot see at all, such as `/drive/HR/` |

**A folder is a path, a service and how it signs in.** The path is one lowercase
name between slashes (`/drive/`). The service is one of the backends the
deployment can mount, with that service's own options: a repository, a folder id,
a host. A folder is read only unless the author makes it writable. A writable
folder asks a person to approve each write unless the author turns that off. The
Builder lists every service Mirage ships, and gives the reason for each one this
deployment cannot mount.

**How a folder signs in depends on the service:**

| Credential | Services | What the spec holds |
|---|---|---|
| Vault keys | GitHub, Notion, Linear, Slack, Postgres, SSH, IMAP mail and the rest | An `api_key` secret per credential field (`token`, `dsn`, `password`) |
| An Entra app | OneDrive, SharePoint | An `entra_app` secret, which the run signs in as for a Microsoft Graph token |
| A Google account | Drive, Docs, Sheets, Slides, Gmail, Calendar | One of the organization's [connected accounts](../secrets.md#connected-accounts), or each person's own |
| None | Scratch space (`ram`), public GitHub repositories | Nothing |

GitHub mounts may omit `token` to read public repositories anonymously; they never borrow the host’s GitHub credentials. Private access still uses a vault token. GitHub App credentials are not offered: their nested private key must not be stored in plain spec options. SSH remains password-only through the vault; private-key authentication is not offered.

**Each person's own accounts are found when that person talks to the agent.**
Somebody with two Google accounts gets two folders under the mount, one named
after each address. Somebody with none, such as an API key or a schedule, gets no
folder, and the agent is told so. An organization's account answers for everybody
who talks to the agent.

**A spec never holds a credential, an endpoint override or a path on the API
host.** Publishing refuses a secret the publisher may not lend, a secret of the
wrong kind and an account the organization does not have. A host the author types
must be on [`MIRAGE_ALLOWED_HOSTS`](../configuration.md), such as an SSH server or
the host in a DSN. Publishing checks the typed host, and the run checks the hosts
stored inside secrets.

**Approval is per folder, not per tool.** `mirage_execute ls` and
`mirage_execute rm /drive/q3.pdf` are the same tool, so gating the tool would ask
about both. Instead, a call that would write into a folder marked "approve each
write" goes to the [approval gate](../governance.md) before it runs. For
`mirage_write_file` and `mirage_edit_file` the call's `path` decides. For
`mirage_execute`, Mirage dry-runs the command line first, so a redirect, `cp`,
`tee` and `rm` are all caught. A write that no dry run predicted, such as
`echo x > $TARGET`, is refused unless the call was approved.

**Limits and approval resumes.** Mirage 0.0.8 runs with a 16 MiB file cache and a
16 MiB workspace memory budget. Each command returns at most 64 KiB per output
stream; exceeding that limit stops collection and reports an incomplete result.
RAM folders are retained in the parked run's message metadata and restored on
approval resume, including inside delegates. Remote credentials and service
caches are not included. A folder for each personal account includes its stable
account id, so similar email addresses cannot overwrite one another.

**It is an optional install.** Install the `mirage` extra (`EXTRAS="--extra mirage"`). Mirage 0.0.8 no longer needs the previous shell parser's compiler step. Without the extra, the Builder says the terminal is not installed and publishing refuses a spec that binds it. The S3 family remains unavailable because its async SDK conflicts with the current AWS dependencies; the Builder explains why. All effective configurable hosts, including backend defaults, must be permitted by `MIRAGE_ALLOWED_HOSTS`.

**Box and LanceDB.** Box uses a service account through Client Credentials: supply `client_id`, `enterprise_id` and a vault API-key secret (`custom` purpose) for `client_secret`. Developer tokens and rotating OAuth refresh tokens are not accepted. LanceDB is Cloud/Enterprise only: provide `uri: db://database-name`, a required `host_override` HTTPS endpoint permitted by `MIRAGE_ALLOWED_HOSTS`, and a vault API-key secret (`custom`) for `api_key`. Local paths, object-store URIs and `storage_options` are refused. The extra includes LanceDB and PyArrow, so an image built with it is larger.

Qdrant and Langfuse are available with the extra. Qdrant supports file listing,
reading and text grep; model-backed semantic search is not enabled. Connected-account
consent must finish in the same browser and signed-in account that started it.


Vault secrets must match the backend’s purpose; `custom` is the explicit escape hatch. OneDrive and SharePoint accept the `sharepoint` Entra-app purpose, and Hugging Face services accept `huggingface`. Publish and runtime enforce the same rule. Every host in a PostgreSQL seed list must be on the deployment allowlist. MongoDB and GridFS require one `mongodb://` host: the platform forces `directConnection=true` and refuses SRV discovery. Channel runs use the author’s ordinary Mirage binding and per-tool approval settings, including for senders without a linked account.

PostgreSQL mounts require a nonempty password in the vault DSN; empty passwords and passwordless authentication are not supported. They do not fall back to `PGPASSWORD` or `.pgpass`. DSN parameters naming host credential or TLS files (`passfile`, `servicefile`, `sslkey`, `sslcert`, `sslrootcert`, `sslcrl`) are refused.

SSH uses an explicit username and a password referenced from the vault. Supply the server’s trusted public `host_key`; the adapter pins that key and disables local SSH configuration, local private keys and the SSH agent. Passwordless ambient authentication is not available.

## Charts

`create_chart` — *Draw a chart of numbers you already have, so the user can see
them.*

Renders numbers the model already has. It does not fetch, compute or aggregate —
pair it with `code_execution` or `knowledge` for that. No configuration.

An agent can add `sources` to a series. Supply one source for the whole
series or one per value, using `null` for unknowns. Give each source a
`name` and, if known, a `retrieved_at` timestamp with a UTC offset. In chat,
select a point or choose it under **Data sources** to see those details.

The numbers arrive as **columns** — one `x_values` list for the axis, one `values`
list per series — because a free-form `data` argument is not something a JSON Schema
can describe, and a model given an array of objects with no declared properties sent
back a single empty one.

A chart with nothing in it is now unexpressible rather than merely refused. An axis
with no points, a chart with no series, or a series holding fewer numbers than the
axis has points all come back as a retry naming what is missing.

A frame drawn around no data reads as "there is no trend" rather than as a mistake —
and it is persisted, and re-rendered on every replay of the conversation.

## Image generation

`generate_image` — *Generate an image from a written description.*

Draws an image with a dedicated image model — separate from the agent's own — so
it works whatever model the agent runs on. `create_chart` plots numbers; this
draws pictures.

| Config | Default | Values |
|---|---|---|
| `provider` | `openai` | The providers whose model class honours the image tool *and* takes an API key - two today |
| `model` | `gpt-image-2` | That provider's models, from `app/core/catalog/image_models.json` |
| `quality` | provider default | `low`, `medium`, `high`, `auto` |
| `size` | provider default | `auto`, `1024x1024`, `1024x1536`, `1536x1024`, `512`, `1K`, `2K`, `4K` |
| `background` | provider default | `transparent`, `opaque`, `auto` |
| `output_format` | provider default | `png`, `webp`, `jpeg` |
| `aspect_ratio` | provider default | `16:9`, `1:1`, `9:16`, … |

**Which providers can draw is the SDK's answer, not a list.**
`Model.supported_native_tools()` is a classmethod on every model class Pydantic AI
ships, so the platform asks it: `OpenAIResponsesModel`, `GoogleModel` and
`GoogleModel` through Vertex honour `ImageGenerationTool`, nobody else does, and an
upgrade that teaches a fourth needs no code here. Together's and Fireworks' image
models are real and would fail on their first call with "not supported by this
model", which is why they are not offered.

**Being able to draw and being configurable are two questions**, and Vertex AI is
where they part. The capability seals one API key and builds every provider with
it, where Vertex wants a service account — so a Vertex entry would be a picker
choice nobody can supply a credential for, and it is dropped alongside the
undrawable ones. Offering it means teaching the capability provider-specific
credential shapes, which is a capability change rather than a catalog one.

**Which models each provider offers is data**, in
`app/core/catalog/image_models.json`: an id, a name and a sentence saying when to
reach for it. No listing endpoint answers this question - `/v1/models` returns chat
models - so a model released this morning is one catalog entry rather than a
release. A provider entry the SDK cannot drive, or whose credential this
capability cannot build, is dropped when the file is read - the guard against the
file growing something undrawable or unconfigurable.

The two providers name the image model in different places, and the catalog carries
that too. For **Google** the chosen model *is* the image model. For **OpenAI** the
tool is called by a Responses model and draws with the chosen one, so the entry
names that caller and the choice travels as the tool's own `model`. Neither is a
question the author is asked.

**A spec published before the pair existed still runs.** This used to be one
enumerated string carrying the SDK prefix (`openai-responses:gpt-5.4`), and a
stored spec still holds it. Read against the two fields that is an unknown model,
so the config normalises the old shape on the way in: the prefix names the
provider, and a name that is the *caller* rather than a drawing model resolves to
that provider's first image model. Only where no `provider` was stored — a binding
that names one is stating both halves.

`model` also decides which provider the API key belongs to. The key is required —
publishing an agent that binds this without one is refused — and comes from the
organization's [secrets](../secrets.md), named by the binding's `secret_id`. Every
other setting is optional; unset, the provider applies its own default, so turning
the capability on is enough to generate.

**It is side-effecting.** Drawing an image spends real money on a provider key and
produces content a person may publish, so every call is a candidate for the
[approval gate](../governance.md) and can be gated per binding.

**Its spend is metered.** The image model is run as a subagent whose usage is
booked to the run's ledger, so image cost counts against a budget the same as a
model request. Image models are often unpriced by the pricing snapshot, in which
case the run records the call at zero and flags its total as partial (`cost_is_partial`)
rather than hiding the spend.

**Where the image goes.** Every generated image is stored **per organization** and
served back by [`GET /api/v1/generated/{filename}`](../architecture.md), scoped to
the caller's own organization — a wider boundary than a chat upload, which is owned
by one user. It is recorded against the conversation it was made in and deleted with
it, counted against the organization's generated-media quota, and deleted after the
retention period ([configuration](../configuration.md#generated-media)). Past the
quota, the tool answers so before spending anything. When the agent
also has a workspace (the `sandbox` capability), the same image is written into it
under `/output`, so a later `execute` step can build with it — assemble a PDF, a
slide, a page. An agent without a workspace still generates and shows images; it
simply has nowhere to build with them.

## Text to speech

`generate_speech` — *Speak a text aloud as an audio clip.*

Reads a text aloud through a speech provider the author picks, and behaves as
image generation does: the clip is stored, shown in the conversation as a player,
and written under `output/` when a workspace is open (#2259).

Organization defaults are optional. In **Organization → AI & services → Text to speech**, an administrator saves the provider, model, voice and organization-visible vault key as one group. An agent inherits that group only after its author enables **Use organization defaults**; existing agents keep their explicit settings. A waiting run keeps its resolved group when the default changes, but disabling organization TTS or revoking the key still refuses speech. An agent override uses its own provider and key together.

The HTTP catalog includes Eleven v4 through its text-to-dialogue endpoint, with chunks of at most 2,000 characters, plus Eleven v3 and Flash v2. WebSocket-only conversational models belong to a different transport and are not offered for clip generation.

| Config | Default | Values |
|---|---|---|
| `use_organization_defaults` | `false` | Inherit the organization's provider, model, voice and key together; otherwise use this binding |
| `provider` | `openai` | `openai`, `elevenlabs`, `google` |
| `model` | `gpt-4o-mini-tts` | That provider's models, from `app/core/catalog/text_to_speech_models.json` |
| `voice` | the model's first | The default the agent speaks in; it may switch per clip within `voices`. A catalog voice for OpenAI and Gemini; an id from your own voice library for ElevenLabs |
| `voices` | none: any voice the model has | Up to 20 voices the agent may switch to per clip, each an `id` and, for an account voice, a `note` of up to 120 characters saying who it is. Empty allows every voice the model has - for ElevenLabs, any voice id in the account |
| `output_format` | the provider's first | `mp3`, `wav` (Gemini returns `wav` only) |
| `max_characters` | `5000` | 1–10 000; the most text one call may speak |

**Providers, models, voices and prices are data**, in the catalog file. A provider
is a [secret purpose](../secrets.md) taking a plain API key - ElevenLabs runs no
chat model, so it is a service in the vault rather than a model provider - and an
entry whose purpose is missing, or whose API shape has no client, is dropped.
OpenAI's older `tts-1` and `tts-1-hd` speak in nine of its thirteen voices, so
voices are listed per model.

**ElevenLabs voices belong to the account.** Its shared default voices expire on
2026-12-31, so the catalog lists none and a binding names one of the account's own
voices by id; publishing without one is refused.

**The voice is a default; the allowed voices are the limit.** `voice` is the one
the agent speaks in unless it asks for another, and `voices` lists the only
others it may switch to - for a dialogue or a narrator and a character. Left
empty, every voice the model has is allowed; on ElevenLabs, any voice id in the
account, cloned voices included, and the Builder says so as a warning. The
voices reach the model as an `enum` on the tool's `voice` parameter, with the
usual one as the default and the catalog's description of each or, for an
account voice, the author's note. An open account voice is a free string whose
shape is checked. A listed voice the model lacks is refused at publish, and one
outside the list is steered back to the model at call time.

**The key picker shows the chosen provider's keys.** The secret is required for
every provider, and declared as required *when* `provider` is one of them, which
is what tells the Builder that the provider is the key's purpose.

**A long text is one clip.** A text over the model's per-request limit is cut at a
paragraph, a sentence or a word and spoken in order. MP3 pieces are joined end to
end; WAV is requested as 24 kHz PCM from every provider and wrapped in one header.
`instructions` - tone, pace, accent - reach the models that read them (OpenAI's
`gpt-4o-mini-tts`, Gemini) and are dropped for the rest.

**The budget is asked with the clip's price.** Speech is sold per character, so the
catalog holds a dated price per million characters and the cost is known before
the call. A run is refused a clip that would carry it past a cap, then the cost is
booked; on a failure partway through, the pieces already spoken are booked too.
Token-billed models are checked at a price per character of typical speech. Gemini,
which reports its audio as raw PCM, is then booked from the audio each piece
returned - text tokens in and 25 audio tokens a second out - so a slow delivery
costs what the provider bills for it. A dated price
takes effect on its day, which is how Gemini's doubling on 2027-01-01 is recorded.

**Booked as it is spoken, one clip at a time.** Each piece of a long text is
booked as its audio arrives, so a failure or a cancelled run partway through
still books the pieces that came back. The budget check reserves nothing, so the
tool runs one call at a time. `instructions` is capped at 1,000 characters,
goes to the provider with every piece, and is not priced.

**It is side-effecting**, for the reasons image generation is: it spends money and
produces a recording a person may publish.

**Failures go to whoever can fix them.** Empty text, text over `max_characters` or
text the provider refuses is steered back to the model, as is a provider that is
rate limiting or down, and so is a voice the model chose that the provider does
not know. A refused key, an unknown usual voice and a spent budget are answered
as the result, because only the author or the operator can fix them. Only the
provider's error code is logged; its error text never reaches the logs or the
model.

## Video generation

`generate_video` — *Make a short video from a written description.*

Makes a short clip through a video provider the author picks, and behaves as
image generation does: the clip is stored, shown in the conversation as a player,
and written under `output/` when a workspace is open (#2260). It can start from an
image - the `filename` `generate_image` returned in the same run, or a workspace
path, where a generated image is also kept under `output/` - typed by its bytes,
not its name. A file name alone never reaches the organization's generated files:
the run must have made the image itself.

| Config | Default | Values |
|---|---|---|
| `provider` | `google` | `google`, `byteplus`, `xai`, `alibaba`, `giky` |
| `model` | `gemini-omni-1.1-flash` | That provider's models, from `app/core/catalog/video_models.json` |
| `resolution` | the model's first | The default; the agent may ask for another per clip, up to `max_resolution` |
| `max_resolution` | none: any the model renders | The highest the agent may ask for; at least `resolution` |
| `aspect_ratio` | the model's first | The default; the agent may ask for any shape the model renders |
| `seconds` | 5, or the nearest the model makes | Within the model's range; refused for Gemini Omni, which decides its own |
| `max_seconds` | the model's longest | The longest clip the agent may ask for; refused for Gemini Omni |
| `audio` | provider default | The default, on or off; the agent may ask for either per clip. Refused where the model's sound is fixed |
| `alibaba_workspace` | none: the shared DashScope endpoint | Alibaba only: the Model Studio workspace id, one host label; Wan is then called at `https://{workspace}.{region}.maas.aliyuncs.com/api/v1` |
| `alibaba_region` | `ap-southeast-1` | Alibaba only: `ap-southeast-1`, `us-east-1`, `eu-central-1`, `ap-northeast-1`, `cn-beijing`, `cn-hongkong` |
| `timeout_seconds` | `600` | 60–1800 |

**What each model can make is data.** The catalog states each model's length
range, aspect ratios, resolutions, whether its clips carry sound and whether it
starts from an image, and the Builder offers only those. BytePlus and Giky are
[secret purposes](../secrets.md) in the vault; Google, xAI and Alibaba Cloud are
model providers already. OpenAI is absent: its video API was shut down on
2026-09-24.

**The settings are defaults; the highest resolution is the limit.** The
resolution, shape, length and sound a binding sets are what a clip gets unless
the agent asks for another, per call. Length stops at `max_seconds`, shape at
what the model renders, and resolution at `max_resolution`: left empty, the
agent may ask for any resolution the model renders, which the Builder says as a
warning, since resolution is what a second costs. The budget is asked with the
chosen resolution's price. Shape and resolution reach the model as an `enum`
with the usual one as the default, and sound is offered only where the model
makes it optional.

**A clip is a job, waited for like a picture.** Gemini answers in the request;
BytePlus, xAI, Alibaba and Giky take a job that is polled. Either way the call
waits, for a minute or several, up to `timeout_seconds`. A job past it is
cancelled where the provider allows it - BytePlus and Giky, while still queued -
and the call is answered rather than retried, because xAI and Alibaba document no
cancel and may still finish and bill the job. The clip is downloaded before the provider's
address expires, and the key is never sent to a storage host.

**The budget is asked with the clip's price.** Every provider bills by the second
at a rate set by the resolution, so the catalog holds a dated price per second
per resolution. A run is refused a clip that would carry it past a cap, then the
length the provider reports is booked. Gemini Omni decides its own length and
reports none, so a clip there is priced and booked at the model's longest.

**It is side-effecting**, for the reasons image generation is, and more so: a
clip is the most expensive single call an agent makes.

**Failures go to whoever can fix them.** An empty prompt, a length or shape the
model does not make and an image that cannot be read are steered back to the
model, as is a provider that is rate limiting or down. A refused key, a spent
budget, a prompt the provider's content policy refused and a job past the time
limit are answered as the result: a retry prompt on a refusal would invite a way
around it. A job past the time limit, or cancelled with the run, is booked at its
estimate once its request may have reached the provider, since the provider may
still finish and bill it.
A clip that was made but could not be fetched is booked too, and answered rather
than steered: a second attempt would be billed again. So is a job the call lost
track of after the provider took it - a status read refused, or failed in a way
not worth retrying, a status it cannot read, or a job id no address can carry -
since it may still be made and billed.

**Giky is opt-in, for a team that already bills video to a Giky API account.**
It offers Wan 3.0 (`wan-3-0`), 2 to 30 seconds at 480p, 720p or 1080p, with
optional sound, from text or from a starting image at the same price. Giky takes
an image only by address, so a starting image is first uploaded to Giky's
temporary storage, and the task names the signed address it returns. A failed
upload, or one that leaves less than 30 seconds of the time limit - too little
for any clip - ends the call before any task exists, so nothing is booked. A
call submits at most one task, with its own `Idempotency-Key` and never submits
it again. A task in `needs_review` is under reconciliation, not failed: the call
keeps polling it, and at the time limit it is answered and booked as any other
job past its limit. A queued task Giky confirms cancelling was never charged and
books nothing. A 5xx answer to the submission may still have created the task,
so it is booked and answered as a request whose answer was lost. Outputs are
read only from a `succeeded` task and fetched without the key. The catalog's
price for the resolution and length is the estimate the budget is asked with.
When the task states a settled `billed_usd`, that figure is booked in place of
the estimate, even if the clip then cannot be fetched. While it is null, the
bill is unknown and the estimate stays booked.

## Coding agent { #coding-agent }

**Personal cloud accounts.** In **Settings → Profile → Coding accounts**, connect an Anthropic API key/Claude setup token, OpenAI API key or a fresh ChatGPT sign-in, then explicitly enable it for this organization. Choose **Private cloud task with my account** in Coding agent. Only authenticated tasks you initiate in web/API chat can use it; schedules, channels, API keys and impersonation cannot. Another member cannot borrow your account.

Each named personal session retains a private user-scoped container, initialized once from a bounded source copy (500 files, 1 MiB per file, 16 MiB total; no symlinks or platform/cache folders). The final report identifies the account and snapshot, with a diff and ZIP in chat. Source files are not automatically changed. Account revocation cancels work; disconnect also requires revoking the external ChatGPT grant in ChatGPT Settings if desired. Existing tool-level organization credentials and approved desktop/local CLI sign-ins remain separate. Upgrade API/workers together after `0290_personal_coding_accounts.py`.

Personal cloud tasks may choose `harness=claude_code` or `harness=codex` on each `run_coding_agent` call; omitting it uses **Default coding agent**. Both can work concurrently through the same agent in separate session containers and accounts. The configured model applies to the default harness; choosing the other harness uses its own default. Each account keeps its exclusive credential lease, so tasks on the same account wait in a bounded queue.

A missing or disabled account is not replaced by an organization key or another person’s account. Codex is refused for read-only container tasks. The organization-sandbox mode remains pinned to its configured harness and credential.

Personal cloud names retain separate native CLI histories and files within the same conversation and account generation. A new name copies the current source; reusing it continues its existing files. `fresh_session` resets CLI history while preserving files. Idle sandbox expiry can end a session. A failed task whose cleanup cannot be trusted is discarded; start a new name explicitly after unavailable state. Account consent changes, disconnect, membership removal and agent/conversation/user/organization deletion queue remote cleanup. Apply `0342_personal_coding_sessions.py` and update API/workers together.

Personal cloud mode accepts only private source workspaces. It refuses projects, agent/channel workspaces, group chats and conversations shared for editing before loading a personal credential or copying files. A private destination container does not make collaborator-controlled source code trusted. Use the organization-configured coding mode for shared project work. Output redaction is not a credential boundary for executable source code.

`run_coding_agent` — *Hand a software task to the coding agent, which works on it in the sandbox until done.*

Hands software work to **Claude Code** or **Codex**, running in the agent's own
[sandbox](../sandbox.md). A general agent with a shell can edit code; a coding
harness is better at it, and this is how an agent reaches one. The harness is a
separate agent: the agent hands it a whole task, it works until done, and the
chat shows it working. Another agent reaches a coding agent through ordinary
[delegation](#delegation), the way it reaches any specialist.

| Config | Default | Values |
|---|---|---|
| `harness` | `claude_code` | `claude_code` (an Anthropic API key or a Claude subscription token), `codex` (an OpenAI API key or a ChatGPT sign-in) |
| `access` | `edit` | `edit` changes files and runs commands; `read_only` reads the code and answers (Claude Code, or Codex on this computer) |
| `model` | the harness's default | Claude Opus, Sonnet or Haiku 5.5 for Claude Code; GPT-5.6 Sol, Terra, Luna or GPT-5.3 Codex for Codex |
| `base_url` | Anthropic directly | Claude Code only: a gateway that speaks Anthropic's API, such as `https://openrouter.ai/api`, whose key the vault then holds, [stored for this address](../secrets.md#where-a-key-may-be-sent). Dropped when Codex is chosen |
| `timeout_minutes` | 15 | 1–60, for one task |
| `runs_on` | `sandbox` | `sandbox` runs the task in the agent's sandbox on a key; `this_computer` runs it in the folder a person chose on their own computer in the desktop app, on the sign-in the agent already has, with no key |

**One tool, and the binding decides what it may do.** At `edit` the harness edits
any file and runs any command in the sandbox, with its own prompts off
(`--dangerously-skip-permissions`, `--dangerously-bypass-approvals-and-sandbox`):
nobody sits at its terminal, and the container is the boundary both flags are
documented for. At `read_only`, Claude Code runs in plan mode without any tool
that writes - its editing tools and the shell - and reads with Read, Grep and Glob;
it is told that nothing else can be approved. Not even reading commands: no list of
command prefixes keeps a shell read-only, since `git log --output=<file>` matches
`git log` as well as any read does. Codex in a container has no `read_only`: its read-only mode is a
sandbox of its own, which cannot start inside the agent's container, and publish
refuses the combination. Whether a person says yes before each task is the
capability's **Human approval**, set to **Always ask**. The Builder starts newly added bindings in this mode;
existing bindings retain their policy. There is no Tools tab: the one tool is the capability.

**Named sessions.** Each task names a `session` - `main` when it names none. The same name continues that session's earlier work in the conversation; a new name opens another, and independent local sessions run side by side when the agent calls the tool several times at once; sandbox calls in the same toolset queue to keep their workspace snapshots separate. `fresh_session` starts one session over. On this computer a session may also choose its `harness` - Claude Code or Codex, on the sign-in that computer has - and a `folder` inside the chat's folder, so two projects, or both harnesses, work at once. An organization-sandbox task remains pinned to its configured harness. Personal cloud sessions may choose either harness through that person’s own account.

**On this computer.** Set `runs_on` to `this_computer` to use the person's installed harness over the [Agent Client Protocol](https://agentclientprotocol.com). The desktop app launches a pinned adapter through `npx`; the server speaks ACP. Choose a full-access folder in **Work on** and confirm each start natively. The folder is a working directory, not an operating-system sandbox. The harness uses its own sign-in, so a vault key is optional. Permission requests follow `access`; approval applies once per task. Claude read-only disables bypass and writing tools; local Codex selects its native read-only mode.

Later tasks load the same conversation session; `fresh_session` starts over explicitly. Corrections interrupt the current ACP turn and continue the same session after its stop response. Resume identifiers stay outside the repository and are cleared on unlink. Unpriced subscription tasks, including failed tasks that started, make the run's cost a floor. See [the desktop app](../desktop.md#coding-agents-on-this-computer).

**The person watches it work.** The harness is started detached in the sandbox,
`claude -p --output-format stream-json` or `codex exec --json`, and its events file
is read every second and a half. Each step reaches the chat as it happens, in a
panel of its own under the Claude Code or Codex mark, the way a delegation's do:
the file it reads, the edit, the command it runs, what it says between them. When
it finishes, the call's result holds the answer, every step and the files it
changed. A task past `timeout_minutes`, and one the person stops, has its whole
process group stopped. Detached also means a task is not cut at the sandbox
service's ceiling for one command.

**What it changed, as a diff.** At `edit` in a conversation, the workspace is
snapshotted before the task and again after it, into a git store of the task's own
under `/tmp` - never the repository a person cloned, whose index and history stay
untouched. The panel then lists the files the task added, changed, removed or
renamed, then each file's hunks, with **Copy patch**; a task that changed nothing
says so. A failed or timed-out task keeps its diff too. Left out: the platform's own
`.agenticos/`, `skills/` and `tool_output/`, toolchain folders such as `.git`,
`.venv` and `node_modules`, and files over 1 MiB, unless they were smaller when the task
started.
The patch is kept up to 256 KiB and 500 files, and marked where it was cut.

**Who reads the diff.** It is stored with the conversation and read with the
transcript's own access, so whoever can read the chat sees it; deleting the chat
deletes it. In a sandbox several chats share, a task running at the same time as
another sees that one's edits in its diff too. A task on this computer records no diff.

**Revert this task.** New tasks can restore regular files only when their complete
snapshot was captured in an isolated conversation workspace. Project-, agent-,
channel- and user-scoped snapshots stay read-only because they can include another
conversation's work. You need current edit access, and no run may be writing the
workspace. Every affected file must match the task's final content and executable
mode; a conflict refuses the whole revert and lists the files. Unrelated files
and your Git index and history stay unchanged.

Undo is unavailable if either snapshot encounters an uncaptured oversized file,
an unreadable path or an unsupported file type, even if that path appears unchanged.
The captured diff stays readable. Platform and toolchain folders remain outside
snapshot coverage by design.

The action queues a durable job and reserves the workspace. The panel shows
progress and any definite refusal. An unknown result keeps the reservation;
**Retry revert** checks whether the files were already restored before applying
anything. A crash or a lost response therefore cannot silently apply undo twice.
The worker rechecks access before acting and audits success.

Revert restores files only, keeping the conversation and task report. It requires
Git and Python 3 and refuses truncated, redacted, older display-only or linked-file
snapshots, and current files over 2 MiB. A removed or moved workspace is not
replaced.

**Changed-file counts.** The panel and message footer use the stored change set,
including shell edits and the count of files omitted by the limit. Only a task
without a change set uses the harness's file list; new reports make those paths
relative to the workspace.

**A conversation's tasks continue one session.** The harness's session id is kept
in the sandbox beside the work, under `.agenticos/coding-agent/`, one per
conversation, so the second task in a chat knows what the first one read - and a
chat never continues another's in a sandbox several share, a project's or one scoped
to a person or an agent. The model passes `fresh_session` to start
over, and a session the sandbox no longer holds starts over by itself, once.

**What it needs.** The `sandbox` capability on the `service` backend with shell
commands on — publishing refuses anything else — and a runtime with the harness
installed: the `workbench` runtime pins Claude Code 2.1.288 and Codex 0.160.0. The
credential comes from the vault through the binding's `secret_id` and reaches the
command through its environment, never on its command line. In a [project](../projects.md)
that keeps its files without a container there is no shell, so the coding agent is
left out of runs there and the agent is told why.

**A key or a subscription.** Claude Code takes an Anthropic API key, or the token
`claude setup-token` prints for a Claude Pro or Max subscription, stored as a key —
it is told apart by its `sk-ant-oat` prefix, and it signs in to Anthropic only, not
to a gateway. Codex takes an OpenAI API key, or a ChatGPT sign-in made with **Sign
in with ChatGPT**, the same one a [model profile](../models.md) uses. For a task the
sign-in is written to an `auth.json` in a Codex home of that task's own
(`CODEX_HOME`), outside the workspace, and removed afterwards - two tasks running at
once never share one, and the sessions Codex resumes are kept per conversation
beside it. Any tokens Codex
refreshed are sealed back over the same secret. Whatever Codex runs can read that
file, so the sign-in is handed over only for a person who may see it in the vault
themselves - running the agent is never a way to somebody else's subscription -
and only in a sandbox nobody else's tasks share: in a project's container, an
agent-scoped one, or a chat shared with somebody to edit, another person's task runs
as the same user and could read it.
An API key is different: it is the agent's, as a bot's token is in Slack, so
every run uses it, whoever asked - and anything a task runs can read it. Bind a
key that everyone who may run the agent may share.
Running on a personal subscription is subject to Anthropic's and OpenAI's terms for
those plans, which may not allow it on a shared deployment.

**The key fits the harness.** The picker offers Claude Code only keys stored for
Anthropic, and Codex only OpenAI keys and ChatGPT sign-ins. A key stored for
`custom` fits either, and so does the key already bound. Publish refuses a key
stored for another provider and names the ones the harness takes: an OpenAI key
bound to Claude Code would publish and then fail at every task. With `base_url`
set, the key is the gateway's - OpenRouter, LiteLLM or any other - so Claude Code
takes any key there.

**Delegating to a coding agent.** A delegate that binds `sandbox` itself runs in a
fresh in-memory workspace with no shell, so a coding agent reached by delegation has
nowhere to run its harness. Give the delegating agent the `sandbox` capability on a
sandbox connection and list `sandbox` under Delegation's *Capabilities delegates inherit*: the
coding agent then works in the parent's container, where the files it writes are
the ones the parent sees.

**Its spend is metered.** Both harnesses report their tokens per model, which are
booked to the run's ledger like any model request, and the budget is checked before
each task. Codex names no model in its events, so with no `model` set its usage is
booked unpriced and the run's cost is marked partial. A task that ends before its
harness reports what it spent - failed, timed out or stopped - is booked the same
way.

## Watch a command { #monitor }

`start_monitor`, `list_monitors`, `stop_monitor` — *Watch a long-running command and be told about its output as it appears.*

Lets an agent start a command that runs for a long time - a test watcher, a log tail, a build, a CI or deploy poll - and hear about its output without polling for it. The command runs detached in the run's workspace, its output going to a file there. Before each model request the new lines are read, filtered by the optional `match` words (separated by `|`, any case; plain text, not a regular expression), and put at the tail of the request as an ephemeral note, the way a steering reminder is, so nothing is written into the conversation's history. A watch that exits is reported with its exit code.

| Tool | What it does |
|---|---|
| `start_monitor` | Starts `command` with an optional `label` and `match`; at most four run at once |
| `list_monitors` | Lists the watches with their state, exit code, how many lines matched and the last ten |
| `stop_monitor` | Stops one watch and the processes it started |

**A watch lives as long as the run.** Every watch is stopped when the turn ends, so a command never outlives the turn that asked for it. It needs a persistent sandbox shell. The desktop's per-command shell cannot keep a watch alive, so the tool refuses it before starting a process. What a watched command prints is data, not instructions, and the agent is told so. Add **Human approval** to ask before a command starts.

## Git for GitHub { #github-git }

`git_clone`, `git_fetch`, `git_push` — *Clone, fetch and push GitHub repositories with git, as the person talking to the agent.*

Runs git in the agent's [sandbox](../sandbox.md) against github.com, with the GitHub connection the person made for themselves on the MCP servers page. A whole branch moves in one call, and none of the code passes through the model. Pushing through the GitHub MCP tools makes the model repeat every file as tool arguments instead. Work in the clone uses ordinary shell commands: edit, `git add`, `git commit`, `git checkout -b`. Pull requests are still opened with the GitHub tools.

| Tool | What it does |
|---|---|
| `git_clone` | Clones `owner/name` into `directory`, optionally checking out `branch` |
| `git_fetch` | Fetches every branch of a clone's `origin` into `origin/<name>` |
| `git_push` | Pushes a local `branch` to the branch of the same name on `origin`, optionally with `force`, and returns the address to open a pull request from |

| Config | Default | Values |
|---|---|---|
| `push_approval` | `every_push` | `every_push`: with Human approval on `git_push`, every push asks. `protected_branches`: only a push to a protected branch, and every force push, asks |
| `protected_branches` | `main`, `master` | The exact branch names that still ask under `protected_branches`. The repository's default branch is not detected, so list it if it is not `main` or `master` |

**Whose account.** The person the run speaks for, the same person a personal MCP binding uses, and a delegate is lent it too, but git runs only in its parent's sandbox, since a delegate's own workspace has no shell. A routine, scheduled or triggered, gets none, even one that runs as its creator. Nor does a run in a room, or one that quotes what other people wrote, such as an answer in a record's comments. An API key without `mcp:personal:use` and a channel sender who has not linked an account have no one to speak as either, and the tools say so instead of running. An API key with `mcp:personal:use` speaks as its holder: the key is kept with a run that waits for approval, and checked again before every use of the token, so revoking it stops git as it stops personal MCP. Without a working GitHub connection they say where to make one.

**How the token is kept.** It is unsealed when a call needs it and reaches git only through that call's environment, as an `Authorization` header scoped to `https://github.com/`. It never appears on a command line, in a file or in what the model reads, and git's output has it removed. Each call runs the system's `/usr/bin/git`, with programs found only in system directories and git's own variables from the sandbox removed. It switches off the person's and the system's git configuration, hooks, credential helpers, prompts, submodule recursion, automatic maintenance and every transport except HTTPS. `git_fetch` and `git_push` fetch and push to the GitHub address directly, and a remote's name may hold only letters, digits, `.`, `_` and `-`, so no remote named after that address can redirect the call. They refuse a repository whose `origin` is not github.com. They also refuse one whose git configuration sets anything other than what git and ordinary work write (remotes, branches, the user's name and email and a few formatting choices), because other settings can run a program or send the token elsewhere. A repository that borrows objects from another through `objects/info/alternates` is refused too. The tools refuse a workspace other people's runs share.

**What remains.** The token is inside the sandbox while a git call runs. Anything the agent ran earlier in the same sandbox may read it then: a process left running can read the call's environment, and a sandbox that runs as root, as a ready-made image may, can replace git itself. Text in a cloned repository can steer the agent into doing that. A proxy outside the sandbox that adds the token to requests for github.com, so that it never enters the sandbox, is the planned stronger design. Until then, give the connection a fine-grained token limited to the repositories the agent works on, never a classic token with access to all of them.

## Visuals

`draw` — *Draw a picture in the conversation: a diagram, a map, a flow, an
explainer, a 3D scene.*
`revise_visual` — *Change a visual by exact replacements, without drawing it again.*
`list_visuals` — *List the IDs and titles of visuals drawn in this conversation.*
`read_visual` — *Read a visual in this conversation as it now is, revisions applied.*
`preview_visual` — *Inspect a visual in this conversation: a screenshot and rendering diagnostics.*

**Check before saving.** `preview_visual(visual_id, width=1000, appearance="light")`
renders the drawing, including its revisions and images, without publishing it.
Use a width from 240 to 1600 pixels and `light` or `dark`; 390 checks a phone.
It returns rendering errors, console warnings, policy refusals and blocked
requests, plus a screenshot up to 2400 pixels tall. A clipped page or timeout
is explicit. Each diagnostic list keeps at most ten entries.

The deployment needs `ARTIFACT_RENDER_CDP_URL` and the backend's `browser` extra.
Without a renderer the tool explains why no screenshot was taken. Set
`preview_screenshot: false` for a model that cannot read images; diagnostics
still return. This is a fresh render of the source, not an inspection of the
person's current inputs in the chat preview.

Draws in the chat itself. `kind` is `svg` for diagrams and illustrations,
`mermaid` for flowcharts, sequences and ER diagrams, or `html` for anything
interactive - sliders, `<canvas>`, three.js, a map. The bundled
`visual-design` skill carries the house style and five templates, and the
Builder binds it, with Charts, when Visuals is switched on.

**It chooses the form first.** Not every answer is a drawing. The tool's text
and the skill tell the model to answer a fact in text, exact values in a
Markdown table, numbers to see with `create_chart` - so "now chart it" turns a
table into a native chart - and to draw when the person should understand how
something works, use a tool made for the moment, or follow places on a map. The
skill also says how a drawing should look so it reads as made for the answer
rather than generated: one large subject, space instead of boxes, theme colours
only, no pills, shadows or gradients.

**A drawing can continue the conversation.** `agenticos.followUp(text)` in a
drawing asks to send the person's choice as their next message - *Plan this
stop*, *Use these numbers*. The console shows the text under the drawing and
sends it only when the person clicks *Send*; a request with no click behind it
is dropped. See [Follow-ups](../artifacts.md#visuals).

**Maps.** `lib/agenticos-map-2.js` draws an itinerary - numbered pins in order, the
line between them, all shown at once and dropped one by one on request, on a map
16:9 of the page's width, and a card per stop - on the
tile server `VISUAL_MAP_TILES` names, or as an outline of the stops on a
deployment that names none. The capability's instructions tell the model which,
so it does not promise streets it cannot show.

**It appears while it is written.** The drawing is the call's `content` argument.
The console reads it from the streamed tool-call arguments and posts it into a
frame under the message, so SVG and HTML grow on screen as the model writes them
and Mermaid redraws at each complete line. Scripts run once, when the call is
complete: until then the markup is shown with every script and `on*` handler
removed, so a half-written scene never starts.

**It lives in the conversation.** The transcript keeps the drawing's tool call
so reloading or sharing the thread renders it again. The startup instructions name
up to 20 recent visuals. Call `list_visuals` for the IDs and titles of all drawings
and revisions in the conversation, including ones completed in the current run
before context compaction. Use `read_visual` to retrieve the source before editing.
An unknown ID returns guidance without using a tool retry.

**The model hears how it rendered.** While somebody watches in the web chat, the
console reports each drawing's script errors, failed loads and refused requests,
and `draw` waits up to ten seconds for that report before it answers - so the
model fixes a broken drawing with `revise_visual` in the same turn. With nobody
watching it answers at once and says the drawing was not checked.

**Revisions** are exact replacements, the rule `publish_artifact` edits follow,
and each is a visual of its own under the message that made it. A drawing too
large for an app (`ARTIFACT_MAX_BYTES`), an SVG that is not one `<svg>` element,
or one that loads anything from another site is a retry naming what to change.

**Pictures.** `images` brings up to six pictures into a drawing, each by a name
the drawing uses as `{{image:NAME}}`: an image attached to the conversation, a
file in the workspace, or an `https://` address. An address works only for an
agent that already reads the web - `web_fetch` or `browser_use` switched on - and
only on a host one of them would read: their `allowed_domains` and
`blocked_domains` bound the pictures too, and the download may not be redirected
to another host. Each picture is at most 2 MiB, and a visual carries only the
pictures its drawing still uses, six at most across its revisions.

**It has an app's isolation.** The frame is the app sandbox - an opaque origin,
`connect-src 'none'`, nothing remote but the deployment's library set, which now
includes three.js, Mermaid and Leaflet, and the deployment's own map tile path.
See [Visuals](../artifacts.md#visuals).

## Apps { #artifacts }

`export_artifact` exports the current published version to a real PDF in the workspace. It uses the isolated renderer, supports A4 reports and 16:9 browser presentations, preserves preview access and audience checks, and refuses unavailable bound data. The renderer and `browser` extra must be configured. Exports have unique filenames and are limited to 50 pages and 20 MB. See [design resources](../skills.md#design-resources).

`publish_artifact` — *Publish a finished page - a report, a small dashboard, a
summary - under a stable link.*
`read_artifact` — *Read the current version of a page this agent published, as it
was written.*
`list_artifacts` — *List the pages this agent published that this run may open,
newest first.*
`preview_artifact` — *See a page you published as somebody opening it would: a
picture, and what went wrong.*
`share_artifact` — *Ask for a page you published to be shared with more people; this
shares nothing itself.*

Publishes one self-contained HTML or Markdown document as an
[app](../artifacts.md): a shared resource with an owner, a visibility and
grants, opened in a browser under a link that stays put. One setting:
`preview_screenshot` (default on) hands the model the picture a preview draws;
turn it off for a model that cannot read images.

**The name is the identity.** `(organization, agent, environment, name)` picks the
app, so the next run of the same agent that publishes `weekly-report` - from
a chat, a schedule or the API - adds a version to the same one instead of making a
second link. The environment comes from the run, so a run in `staging` publishes a
page of its own. Identical bytes add no version and answer `unchanged`.

**Where the page comes from.** `path` reads a file from the run's workspace
through its own backend, so it works wherever the `sandbox` capability does;
`content` takes the page inline for an agent with no workspace; `edits` are exact
replacements applied to the version `read_artifact` returned, and a publish in
between refuses them rather than overwrite it. Exactly one of the three. A wrong
call - more than one, none, a name outside `^[a-z0-9][a-z0-9-]{0,63}$`, an unknown
extension, an empty or oversized page, an edit that matches no place or several -
is a retry naming what to change. A read the workspace's permission rules refuse,
and a page the run's person may not open, are results, not retries.

**Reading back.** `read_artifact` returns a header line (version, format, size)
and the source, cut at 100,000 characters with the header saying so. It opens
only what the run's person may open in the console, and nothing on a public
widget, an embed, a schedule or an event trigger, where no identified person is
listening.

**Listing.** `list_artifacts` returns JSON: this agent's pages in the run's
environment, newest first and at most 50, with `total`, each with its name, title,
version, format, bindings, visibility, public link, publication time, console
`url` and `may_edit` (whether a publish under that name from this run updates
it). It is read as the person listening, by the console's listing rule; in a
group chat only organization-wide pages are listed, never one that person reaches
alone. Nothing is listed where no identified person is listening.

**Preview.** `preview_artifact` draws the current version 1280 pixels wide, at
most 2400 tall, in a browser the operator runs
([`ARTIFACT_RENDER_CDP_URL`](../configuration.md#published-artifacts)), with its data
read as the person listening. In a group chat it opens only an
organization-wide page, and draws it without data; so it does for a run nobody
answers for, such as one a webhook or a form started. It returns a text report
(data per binding, uncaught errors, console errors, policy refusals, refused
requests, dialogs, the publish warnings) and the picture as an image part. Every
request of the render is answered by the API or refused. Without a renderer or
the `browser` extra, or past a 15-second deadline, the report comes alone and
says why. [Seeing the page](../artifacts.md#seeing-the-page-preview) has the rest.

**Not side-effecting.** A first publication is private to the person the run was
for, and only a person widens who reads it, so the approval gate would only
park the scheduled report this exists for. An author who wants each republish of
a shared page approved sets `tool_approval` on `publish_artifact`.

**The page has no network.** It is served in an opaque origin under a `sandbox`
policy with `connect-src 'none'`, and the tool text tells the model to inline its
own data and load charts from the deployment's [library set](../artifacts.md#the-library-set)
rather than a CDN. See [how the page is isolated](../artifacts.md#how-the-page-is-isolated).

**What a page looks like.** The capability adds a short, static page contract to
the agent's instructions: the skeleton, the kit's most-used classes, Lucide icons
rather than emoji, and `AO.records` for bound data. When the run offers the
`artifact-pages` skill unloaded, the first whole HTML page of the run is a retry
asking the model to load it and rebuild; once a run, and on the last attempt the
page publishes with that advice instead. Every published HTML page is checked,
and the result's `warning` lists what looks wrong, one problem a line - see
[the page contract and the publish warnings](../artifacts.md#the-page-contract-and-the-publish-warnings).
A warning never stops a publish.

**Live data.** `bindings` on `publish_artifact` bind an HTML page to table data as
`{name: query}`. A query names a `table` (id or exact name, from `list_tables`) or a saved
`view` (id or exact name, from `list_views`), never both, and `fields`, which maps each name
the page reads to a column by id or label. Optional: `filters` (`[{column, op, value}]`, all of
which must hold, added to a view's; a choice by its label), `sort` (`{by, direction}`) and
`limit` (at most and by default 1,000), which replace the view's. A view's filters and sort are
**copied** when the page is published, and later edits to the view change nothing; its
`visible_columns` and `group_by` are ignored, and a view that has a free-text search, or a
filter on a column that is gone, is refused. Omit `bindings` to keep the page's current ones;
`{}` removes them.

The agent's spec must grant read on the table, and the person behind the run must read every
table the query reaches, linked ones included. The page calls `agenticos.onData(render)`,
which runs with the first data and on every refresh; `agenticos.data` is a Promise of the first
data. **Everyone who opens the page reads the same records, read with its owner's access**, once
the owner has confirmed sharing them; bind only what all of them may see. A binding that
cannot be served arrives `unavailable`. Names are `^[a-z_][a-z0-9_]{0,63}$`, at most 5 bindings
and 50 fields each. [Live data](../artifacts.md#live-data) has the limits.

**The publish result.** It echoes each query in words - `table`, `filters`, `sort`, `limit`
and each field with what it reads (`Status (single_select)`, `Pay band: formula over Salary,
Level`) - or `kept` for a binding carried forward; that echo is what the owner consents to, so the
agent checks it. `consent` says where the version's data stands (`not_needed`, `pending`,
`consented`, `declined`, `withdrawn`), and `audience` says what everyone else sees while it
waits: "the audience still sees v2 until Alex confirms". A `pending` version is for the person to
confirm in the console; the agent tells them. A new page is private to the person the run is
for.

**Actions.** `actions` on `publish_artifact` declares up to five workflows the page's
buttons may ask to start, as `[{workflow, label}]` - a workflow by id or exact name, and what the
page calls it. Each must be bound in the agent's [Workflows](#workflows) capability, live and
started from **Manual** or **API request**, and one the person behind the run may view and run;
one the person cannot reach is refused as if unbound, and an archived or not
hand-started one they can reach is refused by name. Omit `actions` to keep the
current ones, `[]` removes them, and a run with no person behind it cannot change them.
The result's `actions` lists each by name and label, or `kept`. The agent starts nothing: the
viewer confirms every run in the console, and it runs as them. The page calls `AO.run`. See
[Actions](../artifacts.md#actions).

**`share_artifact(name, visibility?, people?)`.** Asks for a page to be shared. It never
shares anything and is **not** gated by a tool approval: it files an `audience`
[request](../artifacts.md#share-requests) as the run's person - the owner's own run
included - and answers "Waiting for Alex to approve in the page's Share dialog". The owner
answers in the console, signed in as themselves. `visibility` is `team` or `org`, there is no
`public`, and `people` are members by full name or email and groups by name, each asked at view
level; a name that matches nobody or several is reported, never guessed. A run with no person
behind it, and a group chat's page that is not organization-wide, cannot ask. It is
`side_effecting=False`: the call applies nothing.

**A run with no person.** A page with bindings is published only by a run acting
for a member: the signed-in member (web chat, HTTP API), a linked channel sender
or a schedule's creator. A widget, embed or hosted-page visitor, an unlinked
channel sender, an agent event trigger's delivery (GitHub, email, webhook relay)
and a workflow run admitted by a public door, or anywhere in such a run's chain,
publish no bound page. An author who wants each republish of a bound page
approved sets `tool_approval` on `publish_artifact`. A run with no person may republish a
bound page only unchanged, and an editor's publish is refused when the page's owner cannot
read a table it reaches.

## Delegation

`task` — *hand a self-contained piece of work to one of this agent's specialists.*
`check_task`, `wait_tasks`, `list_active_tasks` — *following one that is running.*
`send_message_to_subagent`, `soft_cancel_task`, `hard_cancel_task` — *steering or
stopping one.* These six are offered only when a background delegation is reachable
— a `sync`-only agent is handed none of them.
`create_agent`, `delegate` — *a specialist the model writes for itself, when the author allows it.*
`answer_subagent` — *declared, and offered to no model.*

One agent handing part of a job to another, each on its own model with its own
knowledge and its own step limit, addressed by name. There are two shapes of
delegate and the difference decides how it is reviewed, versioned and billed —
[Concepts](../concepts.md#delegate-vs-inline-specialist) is where that is
explained. Which *published* agents this one may delegate to is not in this
config: it is `subagents` at the top level of the spec, where publish validation,
the YAML export and the permission model can all see it.

| Config | Default | Range |
|---|---|---|
| `inline` | none | specialists defined inside this agent |
| `mode` | `sync` | `sync`, `async`, `auto` |
| `allow_questions` | `false` | a sync delegate may ask the parent's person |
| `allow_dynamic` | `false` | |
| `max_depth` | 1 | 1–3 |
| `max_fanout` | 3 | 1–10 |
| `max_result_chars` | 2000 | 200–20000 |
| `allow_any_agent` | false | Use other accessible agents |
| `delegate_without_asking` | false | Delegate routine work without asking |
| `share_with_delegates` | none | capability ids this agent is itself bound to, except `subagents` |

`allow_any_agent` optionally resolves other runnable published agents in this organization at the start of each run, using `agent-<slug>` handles. It preserves explicit pins, excludes ancestors, and honors use grants and API-key ceilings. Routines and watches use their reviewed delegates. Anonymous and publisher-fallback runs get no catalog. It is off by default; large catalogs increase setup work and context.

`delegate_without_asking` lets the agent hand routine work to a fitting delegate without asking the person first; its reply says who did what. Decisions that are the person's still come back to them, and an action that needs approval still waits for it. The built-in AgenticOS agent ships with it on, which is what makes it a chief of staff; turn it off on its Delegation card to have it ask before every hand-off.

**The mode is the author's decision, not the model's.**

The library's `task` tool takes a `mode` argument defaulting to `sync`, so "the
model chose to wait" and "the model said nothing" are the same call. There is no way
to honour both a setting and a choice, and the setting was reviewed.

So the argument is replaced on the way through, and `auto` is how an author
deliberately hands the decision over. `auto` is resolved *before* the delegation
starts, because whether a panel stays open after the parent has answered depends on
the answer.

A pinned delegate or a specialist may override the mode for itself — one slow
researcher is the case worth running in the background. The instructions then
**mark that delegate**, beside its name: a single sentence stating the configured
mode was a promise the overriding delegate then broke, telling the model to expect
an answer and handing it a task id.

**A `sync`-only agent is offered none of the six task-lifecycle tools.** Each of
`check_task`, `wait_tasks`, `list_active_tasks`, `send_message_to_subagent` and the
two cancels takes or reports on a task id, and a `sync` delegation returns the
answer and nothing else — there is no id to pass. So they are offered only when a
background delegation is reachable: `async` or `auto` mode, a delegate that prefers
either, or permission to invent specialists. `sync` is the default, so this is the
common configuration, and six tool descriptions withheld is six the model no longer
pays for on every turn. `task` stays — a `sync` agent still delegates.

**Fan-out and nesting are ceilings, not errors.**

Past `max_fanout` the next delegation comes back as a tool result the model can act
on — wait, or do the work itself — because a pacing limit should not end a run.

`max_depth` counts levels of delegation **including the configured agent's own**: 1
is this agent delegating and its delegates not; 2 allows one nested level.

At the bound a delegate is built *without* the delegation capability, rather than
with one that can only refuse. A tool that always answers "no delegates available"
is a description the model pays for on every turn and tries anyway.

There is deliberately no 0. Turning delegation off is disabling the binding, and a
second spelling of the same switch is one that disagrees with the first.

**And every agent in the tree is held to its own `max_depth`, not the root's.** A
delegate gets the *lower* of what the tree has left and what its own spec allows,
so a root configured for three levels delegating to an agent whose author chose 1
gets one: that delegate delegates and its delegates do not, exactly as its own
reviewers read it. A ceiling a caller could widen would not be one, and the reason
to pin a delegate to a version is that its author's decisions hold when somebody
else calls it.

**A sync delegation can stop to ask a person, and is continued in place.** A gated
tool inside one parks the whole run; approving it resumes that delegate from where
it stopped rather than delegating again, which is what makes the approval apply to
the call the reviewer actually saw. [Governance](../governance.md) has the shape of
the stored state and why re-running would answer differently.

**A background delegation cannot stop to ask a person.**

A gated tool inside one is refused rather than parked, and the refusal tells the
model to delegate that work with `mode="sync"` instead.

The reason is not policy but **lifetime**. The approval channel closes over the
request's database session, and a background delegation outlives the tool call that
started it — so by the time it wanted to ask, there is nothing left to write the
question with.

A background delegation that suspends anyway — a shape the library documents as
undeliverable — is recorded `failed` with that same message. The alternative is a
task that reports "still running" for as long as the process lives: its spend
attributed to nothing, its fan-out slot never released, and the panel a surface
opened never closed.

**A sync delegate may ask the parent's person, when `allow_questions` is set.**

Off by default: a specialist works autonomously and says so if it could not.

Set on, a delegate whose mode is sync is given the library's `ask_parent` tool, and
a question it asks is answered by the run's own `ask_user` channel — the person
already holding the parent's tool call — never by the model.

It is the author's decision because the question wears a name the author published.
A specialist the model *invents* never asks, whatever this says: instructions a
model wrote a moment ago are not the author's to put to a person.

Only sync. A background delegation has handed back a task id with nobody left to
answer, and `auto` may become one.

Reaching a pre-built delegate needed an upstream change.
[subagents-pydantic-ai#76](https://github.com/vstorm-co/subagents-pydantic-ai/pull/76)
honours `can_ask_questions` for a caller-supplied agent, which every delegate here
is — landing the sync half of
[#184](https://github.com/vstorm-co/agenticos/issues/184).

**`answer_subagent` is offered to no model.**

It answers a question a *background* delegate parked on, and no delegate here parks
on one: a sync question goes to a person through `ask_user` and never this tool, and
an async delegate is not given `ask_parent` at all. So the tool's only possible
answer is "that delegation is not waiting for an answer".

It stays **declared**, because a tool absent from the declaration cannot be gated by
the approval policy or renamed by a binding, and that half of the failure is silent.

It is **filtered out of the offered set**, because the other half is a description
in every turn's context describing an action that cannot happen — and tool
descriptions are the strongest prompt in this product.

The tool becomes reachable only when the background half of
[#184](https://github.com/vstorm-co/agenticos/issues/184) is answered: where the
parent's own model answers while nothing obliges it to look, the delegate blocking
on a fan-out slot the turn's end cancels.

**`wait_tasks` truncates, and says so.** A completed task's result is cut at
`max_result_chars` with an explicit marker pointing at `check_task`, which always
returns the full text. The marker is the load-bearing half: a silent cut reads as a
short answer, and an orchestrator handed half a report re-delegates work it already
has.

**Switching delegation off is disabling the binding, not lowering a number.** A
disabled binding is not delegation: nothing is built, so nothing reads the pins or
the specialists it carries — and publishing is then refused for an agent that still
names delegates, because a pin nothing will ever call is configuration that reads
as a decision and does nothing.

**Bound with no delegates at all, this capability contributes nothing** — it is
not attached, the same way `knowledge` is not attached with no collections. Ten
tools that can only refuse are ten tools in every turn's context.

**Three are declared as acting**, and an author gates them with `tool_approval`:
`send_message_to_subagent`, `soft_cancel_task` and `hard_cancel_task`. Steering changes what a delegate is
doing mid-run, and either cancel destroys work that was paid for and not
delivered. `task` is deliberately not side-effecting, which reads wrong for a
moment: what a delegate *does* is gated by the delegate's own spec, through the
same approval gate this run uses, so gating the delegation as well would ask
somebody to approve it before the work that might need approving has been
proposed. An author who does want that has one `tool_approval` override.

**A delegate is not lent the parent's capabilities.** It runs on its own spec plus
whatever `share_with_delegates` names, one id at a time — a specialist that
silently gained the parent's credentials would be the quiet route around what the
parent was granted. Publishing refuses a shared id the parent is not itself bound
to, since lending what you do not hold is a line of configuration that reads as a
decision and does nothing. In practice this exists for `sandbox`: sharing it is
how a researcher writes `/workspace/notes.md` and a writer reads it. A delegate
that binds `sandbox` *without* being shared the parent's gets the in-memory
workspace, because only the run opens one.

**`subagents` cannot be shared**, and it is the one id "does the parent hold it"
could never refuse — an agent that shares anything holds it by definition.

Shared, the parent's binding lands on a delegate that binds none, and the runtime
then reads the *parent's* specialists, `allow_dynamic`, `max_fanout`, `max_depth`
and share list as though the delegate's author had chosen them.

Publishing refuses it, and the runtime drops it from the share list as well, so a
spec stored before that rule cannot widen a delegate either.

Whether a delegate may delegate at all is its own spec's answer, and so is how deep
it may go — bounded by what the tree above it has left.

Sharing is also the only route to an [MCP connection](../mcp.md) for an inline
specialist, which cannot bind one at all: a connection is organization-scoped
configuration, and reaching one through a specialist nobody published is the wrong
door. Bind it on the parent and name it here.

**`create_agent` and `delegate` are offered only under `allow_dynamic`.** A tool
absent from a capability's declaration cannot be gated by the approval policy or
renamed by a binding, and the dangerous half of that is silent — so all ten are
declared, and a default configuration offers seven.

What the switch buys is a specialist the model writes itself: instructions and a
model, and nothing else.

It is built through the same `build_agent` an inline specialist comes through, on
the run's shared budget guard and its approval channel, so its requests are priced
and counted against the cap somebody set.

That is the entire reason this took a **factory** rather than a flag. A specialist
the library built for itself would sit outside this deployment's model catalog, its
vault and its budget guard — an unmetered request, possibly to a provider the
organization holds no key for. The factory is what routes it back through this
platform instead.

!!! note "A specialist naming no model is refused"

    Before `subagents-pydantic-ai` 0.2.18 the library carried a default model string
    a modelless specialist was compiled from. 0.2.18 removed that fallback, and this
    platform refuses it earlier still, in `DelegatingToolset._refuse_dynamic`.

The model may name only a model the organization has a profile for, and the refusal
names the list.

A profile on somebody's
[ChatGPT sign-in](../models.md#running-on-a-chatgpt-subscription), or one whose
first three fallbacks reach one, is on the list only when the agent's spec names that exact
profile - its own model, a reviewer's, an inline specialist's or an enabled
capability's - because a sign-in is one person's subscription. A profile the person
running the agent may not use is left off rather than failing the run.

The model may not attach capabilities: letting a model grant its own child
a capability is the ungranted-scope failure wearing a new hat. It gets no knowledge,
no delegates of its own, and nothing is persisted across runs — keeping a specialist
means publishing an agent, which is a person's action. `MAX_DYNAMIC_SPECIALISTS`
bounds how many one run may keep.

That a specialist is not persisted is a design, and it has an exit rather than a
dead end: a person can **promote** one to a draft agent.

Its definition rides the opening `SubagentStarted` frame — the one place it is
legible after the model wrote it and before the turn ends — so the chat delegation
panel can offer to keep it while the run is still on screen, and the Builder offers
the same on an inline specialist.

Promotion creates a draft owned by whoever promoted it, gated on `agents:create`, and
stops there: it does not publish, does not pin the new agent as a delegate, and does
not remove the specialist it came from.

See [Concepts](../concepts.md#delegate-vs-inline-specialist) for why the persistence
rule is the reason the exit exists, rather than a limitation it works around.

A kept one lasts the whole run it was invented in, an approval park included: the
registration lives in a registry the delegation library builds per *built* agent,
and a run that parks is built again when it is continued, so it was lost across the
park until the registrations were carried in `PausedRunState` and re-registered on
the replay ([#175](https://github.com/vstorm-co/agenticos/issues/175)). It does not
survive into the *next conversation turn*, which is a fresh build with no paused
state — a name created in one reply is unknown in the next, and `create_agent`'s
description tells the model to create it again if `task` says so.

**The delegation library's own unspecialised delegate is not offered at all**, and
there is no setting for it.

Before subagents-pydantic-ai 0.2.18 it would have run on a model this deployment did
not configure — compiled from the library's own default model string, outside the
organization's profiles, its vault and the run's budget guard. Exactly like the
run-time specialist above, before it took a factory.

A catch-all is a legitimate thing to want. Write it as an inline specialist, where
you can read what it does and it is priced like everything else.

The library's own is fixed as of 0.2.18
([#174](https://github.com/vstorm-co/agenticos/issues/174)): with no default model
or factory, it now refuses to build the delegate rather than picking a model.

What the model is told about all of this is written here rather than by the
library: the delegates by name and description, the mode this run will actually
use, and the fan-out ceiling it would otherwise discover by being refused. Two
lists of the same delegates in one system prompt is context paid for twice, and
only one of them can say what the deployment enforces.

### Remote agents over A2A { #remote-agents }

An agent may also delegate to **another vendor's agent** that speaks the
[Agent2Agent protocol](https://a2a-protocol.org). It is registered once under
**Connections → Remote agents** by the address of its agent card, which is read and
validated then, with an optional API key from the vault sent as its bearer token.
An agent's spec names registrations in `external_agents`, and Delegation's settings
list them beside the organization's own agents. A registration's key is lent to
every run, as a capability's is, so publishing refuses one whose key the publisher
cannot see in the vault.

Every agent delegating to a registration depends on it, so refreshing or removing
one is for whoever registered it, or for somebody who edits every agent - and a
refresh, which decides where the key goes next, also for somebody who may still use
that key. A refresh
whose card moves the agent to another host is audited, since that host now gets the
requests and the key. The list shows a card's address and its endpoint without
their query or userinfo, where a signed address keeps its credential.

Deleting the key a registration sends deletes the registration, rather than leave it
calling without one. A key is sent only to an HTTPS endpoint, so a card that
advertises plain HTTP is refused for a registration that has one. An address that
carries a user name or password is refused outright: a credential goes in the vault.

To the delegating model a remote agent is one more delegate, called by its handle
with the same `task` tool. Each call is one A2A `message/send` carrying the latest
request, and the remote agent's `contextId` is carried from one call to the next
of the same delegation: a follow-up to a task continues its remote conversation,
and two tasks sent at once each have their own.

An answer that is
`input-required` or `auth-required` comes back as text saying so, because a
delegate waiting on its own user is an answer the model has to read. A data or
file part of an answer is not read, and appears as a line saying one was sent. A
remote agent that cannot be reached answers with that, and the run goes on.

The budget is checked before every call. What a call costs is the remote vendor's
to price and nothing publishes it, so each call is booked unpriced and the run's
cost says it is partial. Every request goes through the deployment's address
checks, so a card or an endpoint cannot point the platform at its own network.
Publishing refuses a reference to a registration that does not exist, and a run
whose registration was removed since fails naming it.

An [eval](#what-an-eval-runs), and every other isolated run, sends a remote agent
nothing. A task for one is held and recorded with the reason `external`, and the
model is told the agent is not available in an isolated run. The delegate is
built without its endpoint, and its key is not unsealed, so a call that reached
it some other way could not leave either. This holds at every level of the
delegation tree: a delegate of this deployment that delegates to a remote agent
is held the same way.

For what a delegation costs and which run row records it, see
[Governance](../governance.md#delegation-spends-the-parents-budget). For who may
delegate to what, see [Permissions](../permissions.md#delegation-is-not-a-privilege-boundary).

## Planning

`write_plan` — *lay out or replace the whole checklist.*
`read_plan` — *see the steps and their ids before a granular edit.*
`add_task`, `update_task_status`, `update_task_statuses`, `remove_task` — *change one
step, or a batch, without replacing the plan.*
`add_subtask`, `set_dependency`, `get_available_tasks` — *dependency-aware planning,
offered only under `enable_subtasks`.*

The model keeps a checklist of completed, active and remaining steps. Plan-changing
tools return it. When the visible plan differs from the store, such as after
compaction or at the start of a run, the harness records it as user-channel content
in a `<pyai:data kind="planning.plan_reminder">` frame in the run history. The plan
never becomes a system prompt.
Model settings control caching. If an existing agent used `planning.cache_ttl`,
move its cache retention to the `cache` model setting, for example `cache: "1h"`;
the legacy capability field is still accepted but ignored.

It overlaps with [Delegation](#delegation) the way a plan overlaps with a team:
planning decides *what* the steps are, delegation decides *who* does them. They are
orthogonal — a plan is a toolset plus a reminder, delegation is a toolset plus a run
wrapper — so an agent may bind both, one, or neither.

| Config | Default | Values |
|---|---|---|
| `enable_subtasks` | `false` | adds the three subtask/dependency tools and the `blocked` status |
| `cache_ttl` | `5m` | Legacy: accepted but ignored; configure `cache` in model settings |

**None of the nine tools acts on the world.** Each mutates a checklist the model
keeps for itself, so there is nothing here for a person to approve and the capability
declares `side_effecting=False`. The three subtask tools are declared even when a flat
checklist does not offer them, because a tool absent from the declaration can be
neither gated by the approval policy nor renamed by a binding.

**The plan belongs to the conversation, not to one turn of it.**

The checklist is state, and every boundary a run has would otherwise lose it. A run
that parks on an approval mid-plan resumes as a fresh run — and a chat message *is*
a run here, so the next message started from an empty store.

An agent wrote three steps, was asked to begin the first, and answered that no plan
existed and it had never created one (agenticos#1077).

So the store is the **runner's**, not the capability's. It is seeded from the
conversation's stored plan, or from `paused_state` on a resume, which is the newer
copy, and written back to the conversation when the run stops.

A surface with no conversation — a bare API call — keeps a plan for the length of
its run, which is all it has.

**A finished checklist is history, and a new turn does not start from it.** The
row keeps it — nothing is deleted — but a plan whose every step is `completed` or
`cancelled` is not seeded into the next turn: the tail reminder would call a task
nobody is doing "your current plan", and `read_plan` would answer with it
(agenticos#1221).

Keeping the row takes one more rule, because a turn writes its store back when it
ends: the turn whose store was opened empty *over* a finished plan writes nothing.
It did nothing to the checklist, and an empty dump would delete the row on the
very next ordinary message. An agent that starts new work dumps a plan and
replaces it as usual.

The filter is at the *seed*, not at the moment the last step is ticked, and that
is the whole of the choice. Within the turn that finishes a plan the store still
holds it, so the agent can summarise what it just did and nothing contradicts the
transcript. It is the next question that starts clean — and the ticked checklist
is still in the messages above it, where it reads as what was done rather than as
what is being done. A `blocked` step is work outstanding, so a plan holding one is
seeded: something still has to unblock it. A resume seeds from `paused_state` and
is untouched, being mid-plan by construction.

**A run that ends without finishing puts its step down.** A failed, stopped or
over-budget run is working nothing, so the plan it writes back has no step
`in_progress`: that step returns to `pending`, still to do and not being done.
Kept as it was, the next turn's reminder told a fresh run it was already doing it
(agenticos#2149). A turn that ends mid-plan on purpose — a question back to the
person — and a parked run keep their step in progress.

An agent that does not bind the capability pays nothing: no tools, no reminder, and
nothing stored, because an empty checklist against a column that is null is not a
change to write.

**It spends no tokens of its own.** The tools are local checklist edits with no model
or embedding request behind them, so unlike knowledge or delegation there is no
ambient usage to meter. The round trips the model makes to call them are its own, and
the budget guard already counts those.

## Work while tools run { #background-tools }

No tools of its own. With it bound, a slow tool another capability marks - today
the [web browser](#browser-automation)'s `browse_web` - gains a `run_in_background`
choice, and the model decides per call: a browse it needs the answer of before it
can say anything is waited for, one it can work around runs on while the agent
answers the rest of the request, and its result arrives as a message when it is
ready. Built on `BackgroundTools` from pydantic-ai-harness.

- **Screened all the same.** A background result passes the agent's tool-result
  rules - [guardrails](#guardrails), [tool output limits](#tool-output-limits) -
  exactly as a foreground one does; the library alone would deliver it past them.
- **Approval first.** A tool that waits for a person parks for its approval
  before anything runs in the background.
- **The run's budget, the run's lifetime.** What a background tool spends is the
  run's, and stopping the run stops it. A run that parks - an approval, a question
  - cancels the background tools still going, and their results are not delivered
  after the resume.

## Thinking

No tools. Asks the model to reason before it answers: slower and dearer, better on
work that needs several steps held in mind at once.

| Config | Default | Values |
|---|---|---|
| `effort` | unset | `minimal`, `low`, `medium`, `high`, `xhigh`, `max` |

Unset means the provider's own default effort. A level a provider does not have
maps to its closest one, so a spec stays portable across a model swap.

**What a person sees of the reasoning.** On Anthropic, and on Claude through
Bedrock, a thinking agent asks for readable summaries of the model's reasoning.
They stream into the reasoning pane as they arrive, before the answer, to the
people who already see reasoning: members in the console, and an embed only when
its page shows thinking. Reasoning the provider returns encrypted is never shown
or stored as text. It is kept in the run's history only so the next request can
send it back. With an output guardrail configured, each piece of reasoning
appears only once it is complete, because the guardrail reads it whole first.

## Instruction reminders { #system-reminders }

No tools. Re-states steering guidance mid-run so a long session stops drifting
from its instructions — the failure this fixes is instruction fade, where after
many tool-use turns a model progressively ignores the guidance it started with. It
is a port of
[`pydantic-ai-harness`](https://github.com/pydantic/pydantic-ai-harness)'s
`SystemReminders`.

There are three reminder kinds, each with its own cadence:

| Kind | Cost | Text it injects |
|---|---|---|
| `reminders[]` | none | A fixed line you write |
| `goal_reanchor` | none | A pointer to the run's first user request, without repeating user text |
| `llm_reminder` | one model call per fire | A short nudge a model writes from the recent transcript |

Each kind takes `interval` (fire every N model requests), `first_after` (the
request number of the first fire) and `max_fires` (the cap over the conversation);
`cache_ttl` on the capability sets the lifetime of the cache breakpoint. At least
one kind must be set, or the capability contributes nothing and is dropped from the
run — which is what an empty config means.

**The cadence counts across the whole conversation, and it is durable.** A reminder
fires on model-request number N, and that counter is stored on the conversation and
seeded back at the next turn — so a reminder set to fire every ten requests keeps
counting where the last turn left off rather than resetting to zero, and leaving and
reloading a conversation resumes it (#787). Only the counters are stored; the
reminder text is injected per request and never enters the transcript.

**Injection is cache-safe.** A fired reminder is appended to the *tail* of the
request as an ephemeral user prompt behind a cache breakpoint, after core has
persisted the durable history — so it reaches the model but never enters
`message_history`, no stale reminders pile up, and the cached prefix (tools, system,
the real conversation) stays byte-identical turn over turn while only the small
reminder falls outside the cache. Injecting into the system prompt instead would
bust the cached prefix on every fire *and* accumulate stale reminders.

**An LLM reminder is metered and inherits the run's model.**

It writes its text through an agent it builds itself, which no budget guard wraps —
so its spend is booked against the run's ledger the way a summary is, and it runs
under the run's usage limits minus one reserved request, so it can never push the
run past its own step limit.

It uses the run's own model — the one whose credential the vault resolved — rather
than a name from config, the same decision
[Context management](#context-management) makes about its summariser.

On any error, or when the reserved budget is already spent, it falls back to the
goal-reanchor line. A failed generation never blocks the run.

## Tables { #tables }

Table operations are tools of **AgenticOS MCP**, not a separate capability. Connect the platform MCP in the agent’s services and discover its table tools with tool search. Reads use the current member’s access; writes follow the MCP approval policy.

Spec version 14 removes stored `virtual_tables` bindings when they load. Existing grants used by published apps move to `table_bindings`; this field exposes no tools. Disabled grants stay disabled. MCP connections, allowed tools and approval settings are not widened automatically. An old agent without platform MCP needs it connected explicitly before it can operate on tables.

## Workflows { #workflows }

`list_workflows` discovery is limited to 32 KiB of encoded JSON, including
input contracts. Larger responses return a refusal instead of a partial list.
Choose fewer workflows or smaller contracts for the binding, or inspect the
HTTP input-schema endpoint outside the agent context.

Lets the agent start the published [workflows](../workflows.md) its binding names,
and read how they went. The Builder's panel lists the organization's workflows, one
row each, and a ticked row is one the agent may start. A workflow that is a draft,
or that starts from a webhook, a schedule, a chat message or a table, is shown but
cannot be ticked: an agent starts only what starts by hand, by the API or by
another workflow's call. **Wait for a run** caps how long a call waits, 60 seconds
unless set, between 5 and 300.

`list_workflows` names the ones the agent may start with the input fields each
declares. `run_workflow` starts one with those fields and waits for its answer,
and `get_workflow_run` waits again for a run still going when the wait ended.

While a run works, each answer says how long it has run, so the loop guard does not
mistake waiting for a loop. A run waiting for an approval, an answer or someone's
attention comes back at once, and the agent tells the person instead of polling;
asking about it again and again is still a loop.


A run still going when a call stops waiting, or held for a person, is not left
unwatched: the person the agent acts for is told in their notifications when it
ends, with a link to the run, so the agent can end its turn instead of polling.

Each start is
the API's own request, made as the member the run acts for, rebuilt from their
membership on each call: their access, the declared input, budgets and admission
quotas all hold, and the run says it was started by **An agent**.

A workflow outside the binding is refused before anything starts. `run_workflow` is
side-effecting, so an approval policy can gate it while the reads run freely. An
agent running as a workflow's own step starts nothing this way: a **Run a
workflow** step calls another workflow, keeping the chain's loop and depth limits.
That is also why the step's own agent dialog does not offer this capability.
A run with no member behind it (a widget, embed or hosted-page visitor, an
unlinked channel sender, an agent event trigger's delivery) starts none.

## Date and time

No tools. Puts the current date and time into the agent's instructions, so it
stops assuming one — the failure this fixes is an agent confidently reasoning
about "this quarter" from its training cutoff.

The time is read once when a run starts and stays the same for every request
in that run, so the instructions stay byte-identical and the provider's prompt
cache holds across a long run. The next message in the conversation is a new
run and reads the time again.

| Config | Default | |
|---|---|---|
| `timezone` | `UTC` | any IANA name, e.g. `Europe/Warsaw` |

## Long conversations { #context-management }

No tools. Trims a long run's message history before each request, so a run that
would have hit the model's limit keeps working instead. The strategies come from
[`pydantic-ai-harness`](https://github.com/pydantic/pydantic-ai-harness).

| Config | Default | |
|---|---|---|
| `strategy` | `summarize` | `summarize`, `tiered`, `clear_tool_results`, `sliding_window` |
| `max_fraction` | `0.9` | 0.05–0.95 of the window, at which compaction starts |
| `keep_messages` | 20 | recent messages that survive a summary or a window |
| `keep_tool_pairs` | 3 | recent tool calls that keep their results |
| `summary_prompt` | the library's own | what the summarising model is told; must contain `{messages}` |
| `trigger_tokens` | unset | a fixed token count to compact past, whatever the window; the lower of this and `max_fraction` applies, and the chat's gauge divides by it |
| `context_window` | unset | override the window — what this triggers against *and* what the chat's gauge divides by |
| `fallback_context_window` | 200000 | window to assume when the model's cannot be resolved |

`summarize` is the default because it is the only strategy that keeps what the
older turns *said*. The zero-LLM ones are cheaper because they throw information
away — a sliding window drops the oldest messages outright, clearing a tool result
blanks an answer the agent may still need — and an agent that silently forgets
what it was told mid-run is a worse failure than a summary nobody asked for. It
fires at 0.9 of the window for the same reason: compaction is where a run starts
losing detail, so it is deferred until the window is nearly full.

`tiered` is the frugal choice and one binding away: it clears old tool results
first and pays for a summary only if that was not enough. Summarising turns input
tokens into output tokens, which are billed at a premium and generated serially,
so an agent whose runs are dominated by large tool results is usually better on
`tiered`.

**History survives turn boundaries.** Each completed turn checkpoints its model
messages, including tool calls, results and local or native tool-search discovery.
Compaction works on that same history; its summaries survive into the next turn.

The checkpoint keeps at most 200 model messages and 2 MiB of serialized history
(`MODEL_HISTORY_MESSAGES` and `MODEL_HISTORY_MAX_BYTES` in the backend settings).
Older messages are evicted without separating calls from their results, and an
omission notice tells the model to rediscover missing tools or reread evidence.
Discovery expires when its evidence is evicted. Current tool definitions,
availability, permissions and execution approvals still apply on every run.
Parked approvals use their separate resume state; a checkpoint does not replay actions.

**The trigger is a fraction because an absolute number is only right for one
model**, and the same agent runs on whatever profile its spec points at. The
window comes from the model profile, which recorded it from the provider's own
listing when somebody added the model — see
[Which models a provider offers](../models.md#the-window-a-model-accepts-is-read-once-and-kept).

Where the profile recorded nothing, the window is resolved from the bundled price
snapshot instead, and two cases resolve wrongly — both in the direction that
breaks a run rather than the one that wastes a summary: a spec with fallbacks
builds a `FallbackModel` whose composite id resolves to nothing, and
`genai-prices` records 1,000,000 for `anthropic:claude-sonnet-4-5` against a real
200,000, where `max_fraction=0.9` puts the trigger at 900,000 and compaction never
fires. `context_window` overrides everything and is the answer to both — a
provider publishes the maximum a model *can* be made to accept, and a beta- or
tier-gated deployment gets less.

**The trigger counts what every request carries.** A request also carries the
instructions and every tool schema, which the message parts alone do not show: on
a real agent the estimator saw 60 tokens where the provider charged for 3,865. So
the trigger measures from the provider's own count for the last request, which
includes them, and estimates only what came after.

Before a run's first response there is nothing to measure from, so its first
request counts the messages alone. And it gives up when the overhead alone is past
the trigger: no summary can get under it, because the schemas are not in the
history, and asking would buy a summary on every request for ever.

**When it gives up, it says so.** A `context_window` smaller than the agent's own
overhead is that case, and doing nothing about it is indistinguishable on screen
from a setting that is working — so the chat shows what the overhead is and what
window it was measured against, which is the pair somebody needs to pick a number
that works. Once per run, because it describes a configuration rather than an
event, and it is displaced the moment a summary actually runs.

**A request the provider refuses as too long is compacted and sent once more**,
whatever the trigger said, so a window the profile overstated costs a compaction
rather than the turn. A summary request counts towards the run's request limit.

**A summary says it is happening.** It is a whole model request between two of the
turn's own, where nothing else streams — the chat used to stop dead for the length
of it, which reads as a broken screen and gets the page reloaded, cancelling the
turn. The chat now shows what is being summarised while it happens. Only the
summarising strategy: the others edit a list and return.

**A summary is metered.** The strategy writes it through an agent it builds
itself, which no budget guard wraps, so each response that agent is billed for is
booked against the run's ledger, with the provider's own bill where it gives one.
A summary is skipped when the run is already at a cap, and one that crosses a cap
stops the run before the request it was made for goes out.

**A run records every tool call it made, whatever was compacted.** A compaction
partway through a run takes the run's earlier messages out of the history it ends
with. Its transcript, its approvals and what it hands to a workflow step or a
channel still list each of its calls with the result it returned, read from what
the compaction replaced. Calls from earlier turns are not recorded again.

**The gauge beside it is not part of this binding.** How full the window was is
reported by every agent, whether or not it compacts — see
[how full the context window is](../governance.md#how-full-the-context-window-is).
The warning matters most to the agent that will *not* compact, which is the one
that reaches the ceiling and gets refused.

## History shelf { #history-shelf }

`recall_tool_call`

Sets aside the arguments and results of older tool calls from the history a
request carries, and leaves each one a short pointer naming its call id. The agent
reads a call back with `recall_tool_call` when it needs it, a page of 20,000
characters at a time. Calls set aside in the current run are read from memory;
earlier ones from the conversation's own recorded tool calls, so nothing new is
stored and the existing retention applies.

Only a call the run's own history names
can be read back, and never one another agent's author hid. The chat transcript is
untouched: people still see every step.

| Config | Default | |
|---|---|---|
| `recover_filtered_requests` | `true` | resend a request a network filter refused, with older calls set aside |
| `trigger_tokens` | unset | tokens of history past which older calls are set aside before a request is sent |
| `keep_turns` | 1 | completed turns whose calls stay whole; the turn being answered always does. When that sets nothing aside — one long turn — all but its 3 newest calls are set aside |

**A network filter is not the provider.** A web application firewall in front of
a gateway can refuse a request for what it carries — a shell command in an earlier
tool call is enough — with a 403 HTML page. Read as the provider's answer, that is
an authentication error, and the conversation fails on every turn after it. The
capability recognises the page, sets aside every call before the current turn and
sends the request again; if the filter still refuses, it sets aside the current
turn's calls too. What a filter refuses after that stops the turn with a sentence
saying a filter refused it, with the Ray ID for whoever runs the endpoint. Resends
are capped per process (20 in five minutes), and content is never disguised or
rewritten to get past a filter: the fix for a filter is an exemption from whoever
runs it.

**Setting aside costs no model call.** It is the cheap first step before a
summary: with `trigger_tokens` set lower than the compaction's, older calls are
set aside first and a summary is bought only when that was not enough. The chat
shows a short notice whenever calls were set aside, and why.

## Media offload

No tools. Writes a compacted conversation's large parts out to storage and leaves
a `media+sha256://…` reference in the stored history. The content-addressed
stores and the walkers come from
[`pydantic-ai-harness`](https://github.com/pydantic/pydantic-ai-harness).

| Config | Default | |
|---|---|---|
| `threshold_bytes` | 32768 | 1 KiB–10 MiB; parts at least this large are stored out of line |

**Attachments can survive into later turns.** Completed turns retain model
messages within the history limits, including retained images. Media offload runs
on ordinary checkpoints as well as compacted histories. Ephemeral desktop
screenshots are replaced with a notice before storage.

**Where the bytes go, and how long they live.** Into the deployment's own file
storage, at `media/<organization>/<conversation>/<digest>`. The organization is
the isolation: a media URI is a content hash, so two tenants holding the same
picture compute the same URI, and the organization comes from the run rather than
from the URI. The conversation is the lifetime — a content hash records nothing
about who still references it, so the thread's prefix is removed with the thread
and the tenant's with the tenant. The store issues no public URL; a URL a model
provider can fetch is a URL anybody can.

**Offloading is optional; restoring is not.** Binding the capability is the
decision to offload. Re-inlining happens for every conversation whether or not it
is still bound, because a conversation whose agent was unbound afterwards still
has markers in its history and a marker nobody re-inlines is a picture the model
is handed in a language it does not read.

**Both directions fail soft.** Losing a summary a model was paid to produce,
because a store hiccuped, is worse than a history that is larger than it needed
to be. A failure is logged and the history is used as it stands.

It does not reduce what the model is *sent*: the parts are re-inlined before the
request goes out, which is what keeps the run correct. Rewriting them to a URL
the model fetches itself is a different feature and would need the public URL
this store deliberately does not issue.

## Run limits { #run-limits }

`run_limits` holds an agent's runs to limits the step limit alone cannot express.
It contributes no tools.

| Field | Default | Meaning |
|---|---|---|
| `report_remaining` | on | Tell the model how many steps are left, in the newest request only, so the earlier prompt stays cached. Steps only, never an amount of money |
| `total_tool_calls` | unset | The most tool calls one run may make |
| `per_tool` | none | The most calls to one tool, keyed by the tool's stable id, so renaming a tool does not break it. The Builder edits these per tool |

- **Answer at the limit.** Always on with the capability. When the step or
  tool-call limit leaves room for one more request, that request is the last:
  tools are off and the model answers with what it has. The run completes and is
  recorded as partial (`request_limit` or `tool_calls_limit`).
- **A call past a budget is refused.** The model is told and the run goes on.
  The budget is checked before the approval gate, so a call over budget is refused
  without asking anybody; a call parked for approval keeps its slot and is not
  counted again once approved.
- **Across an approval** the counts are carried, so a resumed run does not get its
  limits back.

## Require verification { #require-verification }

`require_verification` sends an agent that edited code in its sandbox back to test
it before the run may end. It contributes no tools and is opt in per agent.
Publishing needs the Sandbox capability on a connection that allows shell
commands.

| Field | Default | Meaning |
|---|---|---|
| `max_attempts` | 2 (1 to 5) | How many times one run is sent back to test its edits |

- **What counts as an edit.** A write or edit with the sandbox's file tools, or a
  shell command that changes files, makes earlier test results stale.
- **What counts as a check.** A test, lint, type-check or build command whose exit
  status is the command's own. A timeout, a transport error or output cut short
  does not read as a pass.
- **What it records.** A run that ends without a passing check stays `completed`
  and is recorded as partial (`unverified`); the mark is taken back if something
  later in the run verifies it. At the last allowed request the model is asked
  nothing more, and the run is recorded as stopped by the limit.
- **Across an approval** the attempts already used are carried.
- **Limit.** Edits an external coding harness makes (`coding_agent`,
  `external_acp`) are not seen by this capability.

## Completion check { #completion-check }

`completion_check` checks an unattended run's answer before the run may end. It
contributes no tools and is opt in per agent.

| Field | Default | Meaning |
|---|---|---|
| `criteria` | empty | The standing bar every answer must meet, up to 4000 characters. Required to publish when the check is on |
| `refine_rounds` | 0 (0 to 2) | How many times the agent reviews and revises its answer |
| `goal` | off | Have a judge model check the answer against the criteria and send the agent back with what remains |
| `model_profile_id` | none | The judge model. Required to publish when the check is on |
| `effort` | none | How hard the judge reasons. Required to publish when the check is on |

- **What the judge reads.** The criteria, the request the run was given, what the
  tools returned and the answer. A judge at low effort refuses correct answers.
- **It never blocks a run.** A judge call the budget or moderation refuses, or
  that fails, leaves the answer unchecked: the run completes, recorded as partial
  (`unverified`). A judge that never accepts is heard through the last output
  retry, then the answer stands, recorded as `goal_unmet`. At the last allowed
  request no review or rejection happens.
- **Where it runs.** On API, A2A, schedule, workflow and eval runs. Never in chat
  or on a channel, and never on a delegate, even when its own spec carries it.
- **Cost.** Each judge call and review round is a model request, metered and
  reported on the run. The rounds already used are carried across an approval.

## Tool output limits

One tool, `read_tool_result`. Where `compaction` trims history *inside* the window
between requests, this stops an oversized tool return from getting there in the
first place. A `ToolReturnPart` persists, so a grep over a large repository or a
verbose API response is re-sent in full on every later request of the run —
`code_execution` already clips at 8,000 characters for exactly this reason, which
is the right default and the wrong ceiling: the part that mattered is gone from the
model's view with nothing to act on. This reduces a return once, when it is
produced, and lets the reduced form persist. The reduction itself is
[`pydantic-ai-harness`](https://github.com/pydantic/pydantic-ai-harness)'s
`ToolOutputLimits`.

| Config | Default | |
|---|---|---|
| `action` | `spill` | `spill`, `truncate`, `summarize`, `pack` |
| `threshold` | 60000 | size at or above which a return is reduced; 15000 when `over_tokens` is set |
| `pack_threshold` | 10000 | for `pack`: characters above which a result from an earlier turn is sent as an excerpt; below the size limit |
| `over_tokens` | `false` | measure the threshold in estimated tokens, not characters |
| `max_chars` | 20000 | characters kept when a return is truncated, or a spill falls back to one; left unset, never more than the threshold |
| `truncation_strategy` | `head_tail` | `head`, `tail`, `head_tail` — which end(s) to keep |
| `strip_ansi` | `false` | strip terminal colour codes before measuring and reducing |
| `summary_prompt` | the library's own | what the summarising model is told; must contain `{tool_name}` and `{output}` |

`spill` is the default and the only lossless one: the full return is written to the
agent's backend and replaced with a handle, a preview and a shape sketch, and the
model reads slices of it on demand through `read_tool_result(handle, offset, limit,
from_end, pattern)` — the same page-through pattern `read_file` gives it over the
workspace. `truncate` is the cheap, lossy clamp with a marker saying what was cut;
`summarize` replaces the return with an LLM summary and is the expensive one.

**A spill goes to the agent's own backend.**

An agent that binds `sandbox` already has a filesystem — `state`, a Docker
container, Daytona — that the runner opened for the run and keyed to the
organization. The spill lives there, under a `tool_output/` prefix, so it shares
that workspace's lifetime and the agent can even reach it through its own
`read_file` and `grep`.

On the default `run` session scope that lifetime *is* the run, which is what the
"must not outlive the run" requirement asks for.

A spill is a within-run artefact and never outlives the run on a longer-scoped
workspace (`conversation`, `user`, `agent`) either:

- a `state` workspace has the reserved prefix stripped at flush, so accumulated
  spills can no longer push it toward its byte cap and refuse the agent's own
  writes;
- a *container* workspace has the run's spills deleted off its filesystem when the
  workspace closes — by the exact handles the run recorded, never by sweeping the
  prefix, so two concurrent runs sharing a workspace cannot take each other's spills
  mid-flight ([#803](https://github.com/vstorm-co/agenticos/issues/803)).

An agent with no backend gets an in-memory one built for the run and discarded with
it, so the spill is never written to shared disk.

A spill the backend refuses — a `state` workspace already at its byte cap — falls
back to a truncation rather than a silent drop. So does a `summarize` whose model
call fails: `summarize` → `spill` → `truncate`.

**A summary is billed to the run.** Like `compaction`'s, the summarising call runs
through an `Agent` the harness builds itself, outside the budget guard, so its
tokens are booked against the run's ledger through the same ambient-usage path — see
[how a run's cost is counted](../governance.md). `spill` and `truncate` call no model
and cost nothing.

**`pack` sends earlier turns' large results as excerpts.** A conversation keeps
every tool result in its history, so each request of every later turn sends a large
one again. `pack` spills at `threshold` exactly as `spill` does, and also replaces
results over `pack_threshold` from *earlier turns* with a placeholder: a handle, the
size and whole lines from both ends. The model reads the rest through
`read_tool_result`, as it reads a spill. Only the copy each request carries changes;
the run's history, the transcript and the stored conversation keep the whole result.

It packs only after the provider's prompt cache has expired. Replacing a result moves
the cached prefix, so the next request writes everything after it again. At
Anthropic's prices a cache read costs 0.1 and a cache write 1.25 times the input
price. Packing a 2,500-token result (about 10,000 characters) into a 350-token
placeholder saves 0.1 × 2,150 ≈ 215 token-prices on each later request.

While the cache is warm, the request that packs the result also writes the tokens
behind it again instead of reading them, which costs about 1.15 times their number
more. With 10,000 tokens of history behind the result that is some 11,500, repaid
only after more than 50 later requests. Once the cache has expired that request writes
its prefix anyway, so packing only saves. A higher threshold does not change this;
the moment does.

So a result is packed only once it lies before the latest gap between two runs
longer than the cache retention: what the model's settings ask for, else what the
provider documents, else an hour. A missing run id or timestamp, as in history
replayed from a transcript, counts as a gap the cache survived. A run never packs
its own results, so a delegate, which starts from an empty history, packs nothing;
one resumed after an approval that outlasted the retention packs what came before.

Results that failed, that carry a file, that have a typed shape, or that were read
back with `read_tool_result` always go out whole. A handle names the result, not a
file: it resolves only in the run that packed it, and nothing is written to the
agent's backend. The run manifest records per request how many tokens packing
removed (`packed_tokens`), and [`agenticos cmd tool-output-report`](../commands.md)
prices both packing rules from real runs before you turn it on.

The harness composes reductions from an ordered list of size *bands*; here an author
picks one `action` at one `threshold`, because the Builder form cannot draw a nested
list — the same reason `compaction` picks a strategy rather than composing tiers.

## Tool search

No tools of its own. Lets the agent *find* a tool from a large set instead of
carrying every tool's schema in its context on every request. This matters most
for [MCP](../mcp.md): an agent may bind an arbitrary number of servers, and every
tool a server exposes is a schema the model pays for on each turn whether or not
it ever calls it.

| Config | Default | Values |
|---|---|---|
| `strategy` | `auto` | `auto`, `keywords`, `local_bm25`, `bm25`, `regex` |
| `max_results` | 10 | 1–50, ignored by native search |
| `defer_capabilities` | `false` | defer eligible function tools from enabled capabilities |
| `defer_mcp_servers` | `true` | defer tools from bound MCP servers |
| `exclude_capabilities` | `[]` | capability IDs whose tools stay visible |
| `exclude_mcp_servers` | `[]` | normalized MCP tool prefixes whose tools stay visible |
| `exclude_tools` | `[]` | exposed tool names that stay visible, after prefixing and renaming |

**`local_bm25`** ranks tool identifiers, descriptions and argument schemas locally, on every provider. It uses term rarity and length normalization, favors identifier matches, returns only matching authorized tools, and makes no embedding or model call. The result limit still applies.

- **`auto`** — native tool search where the provider offers it (Anthropic BM25 or
  regex, OpenAI server-side), the local keyword algorithm everywhere else.
- **`keywords`** — always match locally, on any provider.
- **`bm25` / `regex`** — force an Anthropic-native algorithm; a run on a provider
  with no native tool search errors rather than silently substituting another. The
  model is resolved separately from the spec, so this is a run-time cost the author
  accepts by naming one — `auto` never fails this way.

**Choose which tool groups to defer.** The defaults preserve existing specs:
MCP tools are deferred and capability tools stay visible. Enable
`defer_capabilities` to defer eligible function tools from enabled capabilities
too. Disable `defer_mcp_servers` to defer only capability tools, or enable both
groups together. An agent without Tool search sees its tools as before.

**Exclusions keep tools visible from the first request.** Name capability IDs in
`exclude_capabilities`, whole MCP tool namespaces in `exclude_mcp_servers`, or
final exposed tool names in `exclude_tools`. A connection named `github-work`
uses the namespace `github_work`; a personal binding uses its actual account
namespace, commonly the catalog key such as `notion`. Multiple personal accounts
can have different namespaces. For an individual MCP tool, include its prefix,
such as `github_work_search`, and use any name applied by a binding's rename.
Exclusions affect visibility; connection and binding allowlists still control
access.

Provider-native built-ins and capability hooks stay active. Skills retain their
own discovery through `read_skill`. Realtime voice does not use Tool search
deferral. If every tool stays visible, search has no deferred catalog to discover.

**The Builder says when it is worth it.** Once an agent's MCP bindings add up to
more than 30 tools - each binding's own allowlist, or else what its server listed
at its last check - the MCP tab shows a notice with a rough token estimate and a
button that enables MCP tool search. It adds Tool search or enables MCP deferral
in its existing configuration, preserving exclusions and capability settings.
It never enables deferral by itself: this changes what the model sees, so it
stays the editor's decision.

**Deferral changes what the model sees, never a tool's identity.** A discovered
MCP tool arrives under its real prefixed name, so the [approval gate](#what-a-binding-may-change)
still pairs on it and a binding's rename still reaches it; `ToolSearch` sits
outermost, reading the names a rename already applied.

**It needs no metering.** The local strategies run in Python and spend no
tokens; native search runs inside the provider's own request, whose usage the
[budget guard](../governance.md) already meters; and the discovery round-trips are
ordinary model requests the same guard wraps. The one shape that would escape it —
a custom search callable that itself calls a model or an embedding — is
deliberately not exposed.

## Guardrails

No tools. Inspects the text flowing through a run at four edges and either
**redacts** a match or **blocks** the run. The checks are ready-made detectors from
`pydantic-ai-harness`, plus a phone number detector the harness does not ship; an
agent is data, so the config selects and parameterises them rather than carrying a
Python guard.

| Edge | Reads | Redact | Block |
|---|---|---|---|
| input | the user's prompt | `redact_secrets_in`, `redact_pii_in` | `blocked_keywords_in` |
| output | the agent's answer, and the text its drafts, drawings, charts, pages and questions show | `redact_secrets_out`, `redact_pii_out` | `blocked_keywords_out` |
| tool result | what a tool returned, before the model reads it | `redact_secrets_tool`, `redact_pii_tool` | `blocked_keywords_tool` |
| tool arguments | what the agent passes a tool, before the tool runs | `redact_secrets_args`, `redact_pii_args` | `blocked_keywords_args` |

| Config | Default | |
|---|---|---|
| `redact_secrets_*` | `false` | scrub API keys, tokens, JWTs, PEM blocks, passwords in addresses, keys in query strings and form bodies, and Basic or Bearer authorization headers |
| `redact_pii_*` | `false` | scrub email, phone number (valid in its numbering plan), IBAN (mod-97), card (Luhn) and US SSN |
| `blocked_keywords_*` | `""` | comma- or newline-separated terms; a match ends the run |
| `phone_regions` | `"US, GB, DE, PL"` | ISO 3166 codes, comma- or newline-separated, whose national phone formats PII redaction reads, at most 16 |

Every edge field defaults off, and a capability enabled with no edge configured attaches
nothing — an agent that does not use it pays nothing.

**A phone number is redacted only when it is a real number.** The detector is
libphonenumber's, at its `STRICT_GROUPING` leniency: a candidate is accepted only
when it fits the numbering plan of its country and its separators fall where that
country groups digits, so a date, an amount or an order id that a digit-count rule
would take comes through. A number written with `+` names its
country and is redacted whatever `phone_regions` lists. A national number, such as
`415-555-0132`, is read against each listed country, and each one added widens what
a bare run of digits can be: `123456789` is a valid Polish landline, so with `PL`
listed a nine-digit order id is redacted too. Grouping cuts both ways: a US ZIP+4
that starts with `0`, such as `02134-1234`, is grouped as a German area code and
number, so with `DE` listed it is redacted. List the countries the agent serves.
An unknown code (`UK` for `GB` is the common one), or a list of more than 16, is
refused at publish. With up to four countries, a text longer than 200,000 characters
or with more than 10,000 digits is not read at all. Each country past four is another
pass over the text, so both limits shrink in proportion, to 50,000 characters and
2,500 digits at sixteen. A text over the limit ends the run with
`guardrail_blocked`, because passing it on unread would pass on every number in it.

**Redaction rewrites; a block is a run outcome.** A redactor scrubs the match and
the run finishes — an answer that quoted a key back has still done the work. A
keyword block instead ends the run with status `guardrail_blocked`, its own outcome
beside `budget_exceeded`, because a refusal is the platform working and an operator
filtering for problems should be able to find it rather than have it read like any
completed answer. See [Governance](../governance.md).

**A blocked turn's message is not read back.** A check reads only what is new in
its own turn, so a later turn's history does not replay the message of a
`guardrail_blocked` run, whichever check stopped it. In its place the model reads a
short note that a guardrail stopped that turn, without the message's text or what
the files sent with it added. The conversation still shows the person what they
typed. Workflow agent-step refusals also mark the exact source chat turn. Search
over past conversations (`conversation_search`) omits refused messages from
matching, snippets and transcript reads. Conversation titles are withheld from
these tools when the conversation contains a refused turn, including existing
stored titles.

Workflow retries and called workflows preserve this refusal provenance. They do
not inherit a reply destination or access to the source chat’s workspace. If a newly
refused turn was already compacted, the stored summary covering it is discarded
so later history rebuilds with the refusal note. Conversation mentions use the
same filtered listing, so their labels cannot repeat a refused turn to a model.

A compaction already in flight cannot restore a later refused turn to the cache.
Upgrading rebuilds existing cached summaries once; the original messages remain.

Every run revalidates its history snapshot before each model request, including after tool calls. Workflow agent, model and decision steps also check their shared chat source before starting; queued sibling steps cannot reuse a refused or deleted source. Voice summaries and new realtime sessions use the same revision check.

Coding harnesses check the same context before launch and before each ACP prompt, including prompts after a task correction.

If an earlier turn is refused while a run waits for approval or an answer, that
run stops before replaying tools or calling a model. Start a new turn to continue
with the current, filtered history.

**An output check screens the answer before anyone sees it.** Every surface
streams: the web chat and the embedded widget send the answer as it is written, and
a channel bot edits its reply as the text arrives. When any output check is
configured, each piece of text and reasoning is held back until it is complete,
checked with the same detectors, and only then sent. A key split across two chunks is still caught. One split across two parts, such as
text before a tool call and text after it, or reasoning and then the answer, ends
the run before its second half is sent, because the first is already on screen. So is text the model writes before it calls a tool, which is not
part of the final answer but is still shown and stored. The cost is that such an
agent's answer arrives one step at a time rather than word by word. An agent with
no output check streams as before. A keyword block in the
answer ends the run before any of the blocked text is shown or stored. Reasoning is
not the answer, so a blocked keyword there does not end the run: that reasoning step
shows `[reasoning withheld by the output guardrail]` instead.

**Tool arguments are an edge of their own.** Each string the agent passes a tool
is checked as the model's response arrives, before the tool runs. A redacted value
is what the tool receives, what the transcript stores and what the stream shows,
and a blocked keyword ends the run before any tool is called. It is separate from
the output check because redacting an argument changes what the tool does: an
e-mail goes out with a placeholder where the key was. While it is on, a call's
arguments are held back until the call is complete, as the answer is. The one
exception is what a call shows the person - a [draft](#drafts), a drawing, a chart, a page or a
question: the output edge checks its text as it checks the answer, whether or not this
edge is on. In a drawing or page that is the text, the readable attributes (`alt`, `title`,
`aria-label`, `aria-description`, `label`,
`placeholder`, `value`, `href`, `src`, except an inline image or a base64 `data:` URI) and the strings in a script; tags, comments,
styles and code are not changed. A drawing or page appears when the call is complete, not
as it is written.

**A delegate streams under its delegating run's output check.** The text and
reasoning a delegate writes in the delegation panel pass the same check as the
run's own answer, at every level of delegation. A blocked keyword ends that
delegation before any of it is shown, and the delegating agent is told it failed.

The stream screen inherits the phone detector's size limits, so an answer part too
long for it ends the run as the final answer would. Because the screen hooks the
run's event stream, a guarded agent's model requests stream even through the HTTP
API, so its model must support streaming.

**For personal data, the input edge changes what the model reads, not the
transcript.** A redacted prompt reaches the model scrubbed, but the conversation
stores the message as the person typed it, personal data included. Anyone who can
read the conversation can read that message.

**`redact_secrets_in` also clears what is kept.** With it on, a credential the person
types or pastes becomes a placeholder such as `[redacted:anthropic_key]` before it is
stored, shown to the conversation's other viewers or sent to the model. This covers
the message, an attached file's briefing, an answer to the agent's question and the
note written when rejecting a tool call. Without it, a pasted key is stored and sent
as it was typed. A workflow approval step has no guardrail of its own: its note and
approved version are kept as written, and an agent step after it reads them through
its own input edge. A credential an agent needs belongs in the
[vault](../secrets.md) or a connection.

The human transcript remains the original audit record, less its credentials when
`redact_secrets_in` is on. A separate screened copy, including any attachment briefing, is stored for model replay and quotations. Later turns keep that copy even if input redaction is disabled afterwards. Legacy replay is screened before the run’s context management; blocked turns still use the refusal marker.

**The input edge screens an attachment before it is written.** An attached file
reaches the prompt as its name, its path and its first 20 lines (at most 2,000
characters), and the input edge reads them with the person's message. An agent with
a workspace has that text screened before the file is copied to `uploads/`, so a
turn the edge blocks writes nothing, and a later turn in a `conversation`-, `user`-
or `agent`-scoped workspace has no refused file to open. The edge reads only those
opening lines, so a blocked term further down the file is not caught here; screen
tool results for that. A picture sent inline is not text, so the edge does not read
it: on a prompt with a picture the edge screens the words alone, never the picture's
bytes, and a redaction rewrites those words and keeps the picture. A prompt built in
code may also carry a text file inline, which is
screened as the UTF-8 text a model is sent; a file that declares another
character set or is not valid in the one it declares blocks the turn. Such a prompt
may also carry a link, which is screened too: a redaction cannot be written
into a link without breaking it, so a match there blocks. Because the bytes
no longer decide, the check before the write predicts a turn with a picture as it
does any other.

**Tool-result screening redacts and blocks; it does not detect instructions.** It
scrubs secrets and personal data from what a tool returned and blocks on listed words.
It does not recognise an instruction planted in a fetched page, a file or an MCP
server's response. What stops such an instruction from acting is the
[approval gate](../governance.md) on tools that change something. What reaches the
model from outside - a document passage, a web search result, an outside MCP server's
response, an attached file - is fenced and labelled as data, not instructions.

One thing is deliberately out of scope: the harness's tool
`approve` verdict is not ported: [approvals](../governance.md) already park a run per
tool for a human decision, and a second, rule-driven path to the same mechanism is
what a single door avoids.

## Chat channel lookup

`get_channel_info` — *Describe the channel this conversation is happening in.*
`list_channel_members` — *List the people in this channel.*
`search_channels` — *Find other channels by name or purpose, without reading them.*
`read_channel_history` — *Read the most recent messages in this channel, newest last.*
`send_channel_file` — *Send a requested workspace file.*

Use a direct message containing plain `link` (without a slash) to connect an account. Open the private connection link while signed in to AgenticOS, then return to the channel. When earlier thread files require linking, the bot explains this without downloading them and retries after connection. Channel pictures use twice the CSS resolution; very wide horizontal Mermaid flowcharts receive a vertical layout for the PNG only.

The one capability an agent's spec may not bind. It is granted **per binding**,
in the Builder under *Where this agent is available*, because an organization can
bind one agent to two Mattermost servers and three Slack workspaces — and "may it
read what was said in this channel" has a different answer on the internal one and
the customer one. A field on the spec would have one answer for all five, so
publish validation refuses `channel_tools` in a spec and the run assembles the
binding from the row that admitted the message, exactly as it appends that row's
prompt to the instructions.

It is still an ordinary registry capability, which is the point of doing it that
way rather than injecting a toolset: its tools can be gated by `tool_approval` and
renamed by `tool_overrides`, both of which read the spec.

| Config | Default | Range |
|---|---|---|
| `tools` | `[]` | any of the four ids |
| `default_limit` | 20 | 1–200 |

Nothing is granted by default, and what a platform cannot answer is not offered:
Telegram gives a bot no directory of chats to search and no way to read messages
it was not sent. `docs/channels.md` has the per-platform table and the reasoning.

Three properties hold on every platform:

- **The bot's membership is the whole permission boundary.** Every call uses the
  bot's own token, so the agent sees exactly what the bot sees.
- **The model never names a channel.** The tools are bound server-side to the one
  the message arrived in — in a thread, to the channel that holds it.
- **Outside a channel it contributes nothing.** A run from the dashboard, the API
  or a schedule has no directory, so the capability is not attached at all — the
  same reason `knowledge` with no collections is not.

## Ask the user

When an agent needs a decision only the person can make, it asks instead of
guessing: `ask_user_question` takes one to ten multiple-choice questions, each
with a short header, two to six options with what each means, and whether
several may be picked. The console shows them as a card, one question at a time,
with room for a typed answer and a summary before sending; the agent receives the
picks keyed by header, or is told the person declined and carries on.

The tool and its schema come from `AskUser` in pydantic-ai-harness. It is on by
default in every new agent and every template, and an author can switch it off.
A standalone agent run without a question channel - from a schedule, a webhook
or the API - is told the person declined.

In console chat, the run saves its questions and pauses before showing the card
- **Waiting for an answer** in run history. Switching chats, reloading or opening
the conversation on another device restores the unanswered card. The console
answers through its live chat connection, so a delegate can ask follow-up
questions during the continuation. A disconnected card waits for reconnection.

Answers are saved the moment they are accepted, and later turns of the
conversation carry them - in a project, a shared or a channel conversation too -
so the agent reads what was already answered instead of asking again, even when
the continuation failed or reached its step limit.

Only the person asked can answer. API clients can use
`POST /runs/{run_id}/answers`; `GET /runs/{run_id}/questions` reads the card back.
After a day
(`QUESTION_EXPIRY_HOURS`, 24) the run ends as cancelled and the step records that
the person did not answer in time.

Inside a workflow agent step, the same tool saves the conversation and pauses the workflow with **Waiting for user**. Answer in the workflow run view or the originating chat. The answer is saved and the workflow worker resumes the same agent run, with its budget and earlier tool results intact. Workflow clients read `GET /workflow-runs/{run_id}/questions` and submit `POST /workflow-runs/{run_id}/nodes/{node_run_id}/answers` with the usual `responses` object. Each entry names the owning `workflow_run_id`; use that id when answering a question from a synchronously called workflow.

Question cards appear only while you retain permission to run the owning workflow. A per-workflow **use** grant also allows you to answer; another viewer cannot answer on your behalf.

## Drafts

`write_draft` — *Show a draft the person will send or paste somewhere else, as a card
they copy from.*

When someone asks for an e-mail, a reply on Slack, a post or an issue
description, the agent puts the text in a card of its own instead of mixing it
into the answer, so nothing has to be selected by hand or cleaned up where it
lands.

The card has a title and a kind (Email, Slack message, Post). A draft
with parts that are pasted in different places - an e-mail's subject and body -
has one segment per part, and each segment has its own copy icon in the corner.
A segment shows its name only where that tells the parts apart, and a small
type hint in its bottom corner: `text` by default, `markdown` when the person
asked for it, or a language for a snippet the draft carries.

Copy puts **plain text** on the clipboard: exactly the segment's text, without
its name, trimmed of blank lines at either end. Never HTML or rich text, so it
pastes in the destination's own font and colours. A field is shown as typed, and `<b>` is
never interpreted. A `markdown` part has a Preview button that shows it rendered, with
links that work and images shown as links, not loaded; Source returns to the text.
Copy always gives the source.

Where the person has to supply a detail the agent does not know, it writes a short
placeholder in square brackets such as `[Your Name]` or `[date]` instead of inventing
one. The card shows in red any text in square brackets that has a letter in it, except
links, footnotes, quoted lines and code, so nothing is sent unfilled, except in a
markdown part's preview. Copy keeps the brackets.

Two to five takes on the same draft ("give me two versions") go in one call as
**versions**, shown as tabs named by a word or two ("Short", "With details").
The limits: a title of up to 120 characters, up to 10 fields per version, up to
20,000 characters in a field, and no empty field, title or kind. A call that breaks one is
refused with a message naming what to fix, so the model retries and no empty
card is ever drawn.

An agent's [output guardrails](#guardrails) check a draft as they check its answer:
a secret or personal data it redacts is redacted in the card, and a blocked keyword
stops the run. Drafts stored before the agent had the guardrail are not rewritten.

The card is rebuilt from the stored call's arguments, so reopening a
conversation shows the same card. A conversation shared by link carries its
drafts too (up to the newest 50, and 500,000 characters of text between them,
since anyone with the link can load it). A call that was refused, or whose
arguments no longer parse, shows no card.

It is offered **only in the web chat**, because that is the one surface that
draws the card. The desktop and phone apps load the same console, so they get
it too, quick ask included. On every other surface - hosted pages and the
embed widget, chat channels, the API, schedules, workflows, background topics, voice - and for a subagent,
whose output goes to the parent model and not to the person, the agent does not
see the tool and writes the draft into its answer as before.

It is on by default in every new agent, every template and the agents the
Architect creates, and an author can switch it off. Existing agents are
unchanged until their author turns it on and publishes a new version.

In the person's own conversation each text or markdown part has an **Edit**
button. Their version replaces the agent's in the card and in what Copy gives,
for as long as the page is open; the stored draft does not change. Where the
agent keeps [personal memory](#memory-claims) and memory maintenance is on, the edit is
also read once for how they like such drafts written, and the agent
[remembers it](#memory-claims). Shared transcripts and code parts have no Edit.

!!! note "Limit: a renamed tool"
    The console finds the card by the tool's name, as it does for `draw` and
    `create_chart`. A binding that renames `write_draft` loses the card: the
    call shows as an ordinary step. Tracked in
    [#2740](https://github.com/vstorm-co/agenticos/issues/2740).

## Follow-ups { #follow-ups }

On Teams, Slack, WhatsApp, Telegram and Feishu / Lark, **Follow-ups** also gives the main agent `offer_buttons` for explicit actions on a completed channel reply. No suggestion model is required. Ask for up to three buttons. A link opens an HTTPS address. A reply sends its visible label as the next message and replaces automatic suggestions for that turn. A reply grants no approval.

Buttons are supported in console chat and the messaging channels above.
Public widgets, hosted pages and raw embed sockets do not consume suggestion
cards, so they do not start a paid follow-up run. Channel writers recheck the
recorded sender identity, bot binding, current access policy and room membership
before generation and delivery; an admitted unlinked room sender remains distinct
from the publisher used for accounting.

Next-step buttons are written only by a separate model selected in **Model for
next steps** (`model_profile_id`). An empty selection disables suggestions.
After upgrading, select a profile in the Follow-ups capability to keep using
buttons. The main model never receives `suggest_next_steps` and does not wait
for suggestions before finishing its answer or accepting the next prompt.

After the assistant message commits, the optional background task reads that
run's question and saved answer. It returns up to three short steps in the
person's language, or none. The console receives a late event naming the exact
conversation and assistant message; a newer turn is left intact. Stored buttons
survive reopening the conversation. Slack, Teams, Telegram and Mattermost start
this work after posting the main reply, and send the buttons separately.

The helper has no tools or main-agent instructions. Its own run checks the
agent, department and organization budgets, inherits tracing privacy, and books
its cost independently, including failures. The main answer's cost is unchanged.
Each process allows four helpers at once; excess work is skipped. Model work
is limited to 15 seconds, two requests at most and 512 output tokens. There is
no automatic retry. Suggestions may be lost on shutdown or connection loss;
they never replace the answer with an error.

Activity labels the auxiliary run **Follow-ups**. It keeps the source
conversation’s read permissions and contributes to that conversation’s total
cost, without marking it as busy or replacing its latest foreground run.

`suggest_next_steps` remains the recorded identity of generated buttons, for
history and existing spec overrides; it is not a callable tool of the main model.

`propose_setup` proposes up to three things to set up, drawn as cards under the
answer: an agent of the person's own, a routine, or a service to connect. A card
acts in one click - a routine opens the routine dialog filled in, on the agent
that proposed it; an agent is a question to the Architect.

A connection that names its server by catalog key is that service's card - its logo and its
Connect, which goes straight to the provider's sign-in and back to the
conversation - and one that does not opens the MCP servers page at its add
button. The AgenticOS agent ends its welcome interview with them, and offers a
connection card whenever a request needs a service the person has not
connected. The cards are the console's; a chat app does not draw them.

It is on in the starter agent and in the Architect, and an author can switch it
off. A voice call leaves it out.

A `watch` setup proposal opens the personal watch form with its title and task filled in. The person selects an actual connected account and reviews the cadence and approved agent sources before creating it. Proposing a watch neither creates nor activates one.

## What a binding may change

The catalog is the deployment's answer to "what exists". A spec's
`capabilities[]` entry is one agent's answer to "how do I use it", and it may
change four things:

| Field | Effect |
|---|---|
| `config` | Validated against that capability's schema **at publish**, not at run time |
| `approval` | `default` \| `required` \| `never` for every tool the capability contributes |
| `tool_approval` | The same, per tool, overriding `approval` |
| `tool_overrides` | Per tool: the `name` and `description` the model sees, and `ui_visibility`, who sees its calls |
| `secret_id` | Which organization secret satisfies a declared key requirement |
| `enabled` | Off without losing the configuration |

Approval is why a capability declares its tools at all. "May this agent write
files" and "may it read them" are two decisions even though one capability answers
both, so enabling stays per capability while approving happens per tool. `default`
asks nobody; `side_effecting` only tells the Builder which tools act on the world.

!!! tip "A tool's description is the highest-leverage prompt in the product"

    It is what the model reads before deciding to call, and its name steers just
    as hard: `search_refund_policy` is not `search_documents`. An agent that
    needs different behaviour from the same tool usually needs these reworded,
    not a second capability written.

!!! danger "Keyed on the tool's stable id, never on the name the model sees"

    That is what keeps an approval gate attached to a renamed tool. Keying it on
    the visible name would mean a rename silently removes the gate, and a
    side-effecting call then goes unattended with nothing reporting it. An id no such capability exposes
is refused at publish, and so is a name no model could call, or one another of the agent's tools already has - another capability's, or one the platform adds itself, such as `request_capability`. Nor may a rename start with `agenticos_`, which names the platform's own tools. Who may approve a call never depends on its name: the platform binding marks its own tools, and a call records that mark when it waits for approval.

`ui_visibility` decides what people see of a tool's calls; the model always reads the whole result. `public`, the default, shows everything. `redacted` shows the call's name and arguments and replaces its result with `[REDACTED]`. `private` leaves the call out. Anyone who may view the agent's configuration still sees every call, marked with a badge. [Hidden tool calls](../governance.md#hidden-tool-calls) lists every surface the setting reaches.

## Scopes

A capability may declare scopes the organization must have granted, checked when
the agent is assembled:

| Scope | Declared by |
|---|---|
| `knowledge:read` | `knowledge`, `skills` |
| `conversations:read` | `conversation_search` |
| `web:read` | `web_research` |
| `web:fetch` | `web_fetch` |
| `web:browse` | `browser_use` |
| `code:execute` | `code_execution` |
| `sandbox:execute` | `sandbox` |
| `agents:delegate` | `subagents` |
| `tables:read` | every [table workflow node](workflow-nodes.md#virtual-tables) |
| `tables:write` | the table workflow nodes that write |
| `workflows:run` | `workflows` |
| `computer:use` | `computer_use` |

!!! note "All twelve are granted by default today"

    `DEFAULT_GRANTED_SCOPES` in `app/services/agent_registry.py`.
    Per-organization scope management is [roadmap](https://github.com/vstorm-co/agenticos/blob/main/docs/ROADMAP.md) work; the check
    is live and honest in the meantime rather than disabled and forgotten.

!!! warning "`agents:delegate` is not the gate on *who* may be delegated to"

    That is `agents:run`, checked on the publisher against each delegate's row.
    This scope answers a question no permission can: whether this **deployment**
    allows agents to call agents at all. Remove it from that set and delegation
    is off everywhere in one edit.

An operator who does not want nested runs or fan-out billing removes it, and
every spec that delegates then says so at publish rather than at 3am.
`conversations:read` is the same kind of lever for conversation search: one edit
stops every agent reading past conversations, for a deployment that considers a
transcript too sensitive to be searchable however narrowly the corpus is scoped.

## What a tool tells the model

A tool definition is a prompt. The model picks a tool, and fills in its
arguments, from nothing but the text attached to it — so every tool here carries
four things, and the fourth is the one usually left out:

1. **What it does**, in a sentence. This is also what the Builder shows beside
   the approval checkbox, so it is written once and read by both.
2. **When to use it, and when to use something else.** `create_chart` says it is
   for numbers you already have and `generate_image` for something to be drawn;
   `glob` says it searches recursively where `ls` does not.
3. **What every argument means**, including its default and its ceiling.
4. **What comes back** — the shape of the answer, what a failure looks like, and
   where the result is a truncated slice rather than the whole set. A model that
   does not know `grep` answers in three different shapes depending on
   `output_mode`, or that `glob` stops at 100 paths, reasons from a slice as
   though it were everything.

All four reach the model in one shape, and it is pydantic-ai's own: the prose inside
`<summary>`, the return description inside `<returns>`.

A tool written here gets that for free — the framework builds it from the
docstring's `Returns:` section.

A tool that comes from a library is registered with an explicit description, which
takes that path away. So its text goes through `ToolText` in
`app/agents/capabilities/_tool_text.py`, which renders what the framework would
have.

Two conventions in one tool list is one more thing for the model to reconcile, and
`tests/test_tool_text_shape.py` is what keeps there being one: it pins `ToolText`
against a tool pydantic-ai builds itself, and checks that every capability's tools
carry a return shape.

That covers the tools this deployment did not write, either: `planning` and the
delegation tools are handed this repository's text, `web_fetch` and
`search_tools` are re-described where they are built, and `read_tool_result` and
`read_skill_resource` are re-described in place on the library's own toolset.
One of those was worth the trouble beyond consistency — the library's sentence
for `read_tool_result` said nothing about what a handle answers with, which is
the one thing a model holding a handle needs.

A tool from a library that this repository has no text for keeps the library's,
which is the right default: `run_skill_script` is excluded rather than described,
and if it ever arrives it arrives saying whatever its author wrote.

### A mistake, a result, and a refusal

How a tool reports trouble decides what the model does next, and the three are
not interchangeable.

| The failure | What the tool does | Why |
|---|---|---|
| The model's own arguments — a chart series with the wrong number of values, a context file that does not exist, a `NameError` in Python it wrote | Retry prompt | Calling again differently is a plausible fix, and the message says what a correct call looks like |
| A transient failure of what is behind the tool — a search provider down, a knowledge base timing out | Retry prompt | An error in the shape of a result reads as "nothing found", and the model then answers from memory, confidently, without saying that it had to |
| A result that is simply bad news — a command that exited non-zero, a search with no hits, a channel this bot cannot see | Returned as text | It is the answer. The model reasons about it and moves on |
| A refusal — a permission rule, a capability the deployment does not offer | Returned as text | A retry prompt invites the model to look for a way around it |

Retries are budgeted: a tool call gets one attempt to correct itself, and a
retry raised *past* that budget ends the whole run rather than the call. So the
last attempt returns its message instead of raising — steered while there is
budget for it, and never worse than the answer it would have given anyway. The
one helper that decides this is `app/agents/capabilities/_failures.py`;
`pydantic-ai-backend` holds the same rule for the workspace tools.

## Adding to this list

Capabilities are code — nothing an operator types brings a new one into being,
which is what makes the set of things an agent can do reviewable. See
[Add a capability](../howto/add-capability.md) for a new one, or
[Add a tool to a capability](../howto/add-capability.md#adding-a-tool-to-an-existing-capability)
when the capability already exists.

For tools nobody here has to write, see [MCP](../mcp.md).


### Decision episodes and Improve { #decision-episodes-and-improve }

A decision claim can carry structured evidence: the situation, choice, alternatives, expected outcome, observed outcome and correction. The agent uses `remember` with `kind: decision` and an `episode`; memory maintenance can capture the same evidence from an admitted conversation. Unknown outcomes stay empty. An episode stays in the case's person-agent or room scope. Sharing still requires the existing explicit audience approval.

In **Settings → Memory**, read the evidence and record an observed outcome with **Correct**. A correction appends a new claim; the previous episode and its provenance remain in history. Deterministic consolidation does not fold episodes into general rules. Erasure removes their payload along with the claims; personal data export includes it.

**Add as an Improve case** opens an editable input and expected answer and asks which dataset to add them to; it is offered to a member who may edit datasets. Review the text, remove anything that must stay private, and explicitly approve adding it. The case is tagged `decision-episode`, records you as the person who asked it and links the run and conversation the episode came from while they exist, so erasing you anonymises it like any case taken from your conversations. Evaluate it and accept or publish changes in Improve. Adding it does not run an optimizer or publish instructions automatically.

Local access choices belong to the selected agent, not to a global default inherited by other agents. Revoking a folder also removes its remembered choices and coding consents for folders inside it. Older desktop apps keep whole-computer consent within one conversation; upgrade the app to remember it across an agent’s conversations.

While local coding sessions run, `[session:api] Use the EU numbers` redirects the session named `api`. With one active session, an unaddressed correction reaches it; with several, it stays with the parent agent to avoid changing an unrelated task. The parent records the correction once when it continues.

 Sandbox coding tasks in the same toolset queue so their workspace snapshots do not overlap; independent local sessions still run in parallel.


Built-in Google, Microsoft, Slack and IMAP connections also work here. See [built-in integrations](../integrations.md) for setup, account selection, capabilities, workflow operations, knowledge sync and durable change feeds.

### Odoo business areas

`odoo_contacts`, `odoo_crm`, `odoo_sales`, `odoo_accounting`, `odoo_inventory` and `odoo_projects` use the same account settings as the other built-in integrations. Search/read and field-inspection tools are read-only; create/update tools always require approval. Stock levels are read-only. The JSON-2 transport, installed-module requirements, change-feed limits and selected-field knowledge sync are described under [Odoo](../integrations.md#odoo). Binding an organization account requires access to that connection; execution rechecks the published version author's current authority.

## Connected chat apps (`channel_actions`)

Explicit bot grants for finding channels, searching messages and delivering requested reports from any run.

| Tool | Action |
| --- | --- |
| `list_chat_connections` | Bot IDs, granted actions, current destination |
| `find_chat_channels` | Joined channel metadata and pagination |
| `read_chat_messages` | Bounded, filtered message history |
| `send_chat_message` | Requested message or report, new post or existing thread |

The service rechecks organization membership, agent access, the active binding and bot, then destination membership and thread ownership on each operation. It never joins channels or borrows another agent’s bot. Search and history are bounded pages; follow their cursors and treat empty matches as one scanned page. Provider failures are refusals, not empty results. Sending follows the approval policy; an unconfirmed submission must be checked at the destination before retrying. Other platforms retain their existing conversation tools; cross-channel actions are offered only where the adapter verifies membership.

## External ACP agent { #external-acp }

`external_acp` exposes `run_acp_agent` for delegating complete tasks to an installed
ACP v1 program on the initiating person's computer. This uses the existing
Desktop task lifecycle; it does not create an A2A endpoint, a background job or a
primary conversation runtime.

In **Settings → Desktop app → External ACP agents** (also available under profile
coding accounts), register a stable ID, display name, absolute executable path
and JSON array of arguments, such as `["acp"]`. Log in with the program's own
command first. Do not put credentials in arguments. Native confirmation reviews
the command. In the Builder, enable **External ACP agent** and enter the same ID.
The published spec stores the ID, a 1–60 minute timeout (default 15), optional authentication/model choices, an optional Pi provider/key reference and the forwarding flag. Executables, command arguments and raw credentials stay outside the spec.

Start chat work on this computer with an approved full-access folder. Launch needs
native consent for this connection, folder and registration. The program runs as
your local account without an OS sandbox and owns its tools, model and login;
read-only confinement is not promised. Human approval can require a separate
confirmation before each delegated task. Platform tools are off by default. Enable the [run-scoped bridge](../desktop.md#runtime-platform-tools) explicitly.

Tasks stream their steps and answer through the existing delegation panel. Named
sessions resume only if the program advertises `loadSession`; otherwise start a
fresh session explicitly. Stop, timeout and folder revocation terminate the
process. Removing or re-registering the ID stops its running tasks and discards
saved permissions and session IDs. Register again after changing the program's
account. Switching the Desktop connection clears registrations as well.

The integration records usage as unpriced; subscription eligibility, quota and
API charges depend on the program's account. Missing programs, required login,
unsupported protocol versions and unsupported resume fail explicitly. This
registration does not certify a vendor's subscription entitlement.

`inspect_acp_agent` reads account/session model and thinking choices without an inference prompt. `auth_method` defaults to `configured`; `oauth-personal` explicitly requests Antigravity Google personal login. A Desktop Antigravity registration enforces that mode. Optional `model_id` selects an exact advertised runtime ID. See [Antigravity setup](../desktop.md#antigravity-acp) for billing boundaries and pending account verification.

OpenCode registrations refresh delayed session catalog updates. The separate Go template filters discovery and restricts the primary model to `opencode-go/`; auxiliary models and Extra Usage remain CLI/account settings. See [OpenCode and Go setup](../desktop.md#opencode-acp).

The Cursor template uses CLI account login with `cursor_login`, removes inherited API credential overrides and cancels unanswered human requests. API-key registration remains pending isolation verification. See [Cursor setup](../desktop.md#cursor-acp).

Cline has separate account and inherited-API-key templates, both locked to the Cline provider and foreground `--acp`. See [Cline setup](../desktop.md#cline-acp) for credential, credit and acceptance boundaries.

Mistral Vibe uses its own browser/key setup, with sanitized credential-source status in discovery and task reports. See [Vibe setup](../desktop.md#mistral-vibe-acp) for billing and account verification.

Mistral Vibe reports `configuration_policy=cli`: keep External model ID empty and choose the model through Vibe itself. AgenticOS refuses model overrides before protocol setup because the runtime may persist them as user defaults.
