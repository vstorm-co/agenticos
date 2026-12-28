# Data protection

Where personal data lives in a deployment, what leaves it and under which
configuration, which controls exist in code with a test behind them, and which
are still open issues. Written for the person answering a data protection
review of one deployment - a DPO, a security officer, an operator - and kept
honest about the difference between what the software can do and what a
deployment has actually decided.

!!! warning "A page is not compliance"

    Nothing here is evidence that a deployment complies with the GDPR. The
    codebase is deployable inside a compliant environment; whether one *is*
    compliant depends on the providers configured, the retention decided, the
    agreements signed and the operator running it. Every such condition is
    named below as something to obtain and verify, never assumed.

The capability inventory also includes the selectable per-conversation desktop coding-agent override, even when the published spec has no coding-agent binding or uses a sandbox. That row describes a possible route, not evidence that it was used.

Your personal data export includes the messages you wrote in rooms. It omits messages from other people and agents in those rooms. After retention removes a room, a reviewer can still see run timings and configuration. The recorded room conversation stays hidden.

Personal-data exports include coding-task filenames and patches from the conversations in the export; their JSON payload counts toward the preflight size limit. Ending organization membership removes that person’s coding connections in the same transaction. Rejoining requires a new connection and fresh consent; it cannot revive the previous grant.

Personal-data exports also include private task boards, their record values, retained change history and column schemas, plus the access reviews of their routines, with each tool's setting. These JSON payloads count toward the export preflight size limit. Shared project, group and organization task tables are not included merely because the person created a task in them.

Personal-data exports show tool calls as a person outside the agent's configuration sees them in chat: a call its agent hides is left out, and a redacted call keeps its name and arguments without its result. The organization can still reach the whole call through the run manifest when it answers an access request. See [Hidden tool calls](governance.md#hidden-tool-calls).

## What leaves by default { #nothing-leaves-by-default }

A fresh deployment holds everything in its own PostgreSQL and on its own disk or
the object storage it is configured with. It sends no prompts, conversations or
documents anywhere. Every external hop is a row or a setting somebody adds
afterwards: a model profile naming a provider, a collection choosing a parser or a
remote embedding provider (which then receives the document chunks), a search
method on a spec, a Logfire token, an MCP server, a channel bot. Remove the row and the hop is gone.

One report is on by default and carries no content: [deployment
diagnostics](#deployment-diagnostics) send installation health, coarse usage
counts, counts of failed runs, jobs and ingestions by closed category, and a
pseudonymous activity signal to a collector. A deployment that wants **no
outbound contact at all** sets `DIAGNOSTICS_ENABLED=false`.

So a deployment that wants **no third party in the chain** configures itself
that way and the software cooperates:

| Concern | The local answer |
| --- | --- |
| The chat model | An `ollama` or `litellm` profile - keyless, pointed at an endpoint you host. Any of the 28 providers with a `base_url` also takes a gateway of yours |
| Document parsing | `pymupdf`, the default, runs in the worker. LiteParse OCR runs in the worker too, or at an OCR server you register as a service connection. LlamaParse is a per-collection choice that needs a vault key; without one, nothing is parsed off-site. Docling is a per-collection choice that sends documents to a Docling Serve you registered as a service connection, on your own network |
| Embeddings | An Ollama you host, or an OpenAI-compatible gateway you choose, registered as a service connection under Knowledge → Integrations and chosen per collection as the `ollama` or `openai_compatible` provider. An Ollama is keyless and the only provider an app-scoped collection may use; a gateway may sit outside the deployment |
| Traces | Leave `LOGFIRE_TOKEN` unset and bind no `observability` token to a spec or an environment. Runs still record a trace id locally |
| Search, browsing, memory, tools | Bind no `search` secret, no `web_fetch` or `browser_use` capability, no MCP connection. The web browser can stay when every site it may open is on `allowed_domains` and its steps go to a model you host |
| Mail | Your own SMTP relay |
| Speech, images and video | For speech to text, no provider at all: keep dictation on `off` or `browser` and channel bots switched off, since a self-hosted speech-to-text server cannot be named yet (a planned follow-up). For speech generation and video, no `text_to_speech` or `video_generation` capability. For images, a profile on a provider you host, or no such profile |

With device dictation in the [iPhone app](mobile.md), iOS recognizes speech on the phone when supported. Otherwise, iOS can send audio to Apple with your permission. The deployment receives the text when you send the message.

Embeddings included: the catalog names OpenRouter and OpenAI, which a collection reaches
with a vault key, and `ollama`, which a collection reaches at a service connection - a
row naming a server the organization or the deployment runs. A collection on `ollama`
sends its chunks and queries nowhere but that host, and pays nobody. A deployment that
must keep documents on its own hardware creates every collection there.

The custom `openai_compatible` provider reaches a gateway through a connection too, and
that gateway may be outside the deployment: every chunk and query goes where its address
points, with an organization Vault key if the connection has one. The [data-protection
report](#verifying-one-deployment) lists the connections as **Service connections**,
with a **Vault key** column that says whether each one sends a credential.

## Who is responsible for what

| Party | Role | What that means here |
| --- | --- | --- |
| The organization deploying it (a city, a company) | **Controller** | Decides purposes, retention, which providers an agent may reach, and signs the agreements with them |
| Vstorm, as the software's author | **Neither**, for a self-hosted deployment | The code runs on your infrastructure. Vstorm never sees your prompts, conversations or documents. While the default collector is in use, which Vstorm operates, it receives [deployment diagnostics](#deployment-diagnostics); with `DIAGNOSTICS_ENABLED=false` or your own collector it receives none |
| Vstorm, if it operates the deployment for you | **Processor** | A data processing agreement is a contract between us, not a setting. It has to exist before the first agent is published |
| A model, embedding, parsing, search or observability provider | **Sub-processor**, chosen by configuration | The platform records _which_ provider and _which_ endpoint each agent uses. Their location, retention and training terms are theirs, and are verified per deployment |

The platform trains and fine-tunes nothing. It sends prompts, documents and
tool results to the providers a deployment configures and stores what comes
back. Whether a provider uses API traffic for training is a property of the
provider's account and terms, and the checklist at the end asks for the
statement rather than assuming it.

## Where personal data lives

Everything below is in the deployment's own PostgreSQL, on its own disk, or in
a service the deployment chose. Every organization-owned table carries an
`organization_id`; a child row - a message, an attachment, a rating - is scoped
through the conversation or user it hangs off, and reading it goes through the
parent's check.

### The database

The aggregate ceiling is checked inside the mutation savepoint, under an organization lock, before commit. An over-limit write rolls back its record and every retained copy, including a batch row; remaining batch rows are reported as refused. Receipt replay, unchanged writes, reads and deletion remain available after a limit is lowered. Retention releases the bytes it removes. Stored PostgreSQL JSONB payload bytes per organization across records, history, receipts and outbox; physical table/index overhead is separate.

Onboarding progress stores only an allowed step identifier and update timestamp on `organization_members`, alongside the recorded completion. It contains no form drafts or additional personal fields. People already allowed to list an organization’s members can read its membership progress in that list. Progress is not inferred from existing profile contents.

`organization_members.last_active_at` records when the person last acted in that organization: a signed-in request, a call with one of their API keys, or a message through a channel bot. It is updated at most once an hour and holds nothing about what they did. It is in the personal-data export. Housekeeping reads it to suggest [reviewing a member who stopped acting](governance.md#housekeeping-members); that suggestion, and the notice about it, go only to people who hold `members:manage` and never to the member. Past a separate, longer threshold that is off by default, the same people may [remove the member](governance.md#housekeeping-members) from the review; nobody is removed automatically.

| Store | Holds | Personal data in it | Purpose |
| --- | --- | --- | --- |
| `users`, `sessions`, `organization_members` | Accounts and sign-ins | Email, name, avatar, hashed password or the Google account id, refresh-token hash, IP address and user agent per session; what the person told agents about themselves - console language, time zone, role, what they work on, working hours - and the first messages written for their empty chat | Authentication and authorization; what every agent is told about the person; the role and the time zone, shown as the person's local time, on the card other members of their organization open (`GET /people/{user_id}`) |
| `oidc_usernames` | The identity provider's usernames, recorded while `MATRIX_OIDC_HOMESERVERS` is set and kept after it is cleared | Each `preferred_username` an OIDC sign-in carried, exactly as sent, and the account it names. A name that two accounts presented, or that its holder stopped using, keeps its row with no account; deleting the account leaves the name the same way, so it never links somebody else's Matrix account. The personal-data export includes the name the account holds | Linking a Matrix sender to their account without `link` ([Matrix](channels.md#matrix)) |
| `browser_sign_ins` | A person's kept sign-ins to sites, for the web browser | The site, the organization, when it was last used, and the session itself (cookies and the site's `localStorage`) sealed through the vault under the person's own scope | Starting a later browse that acts for them already signed in. The personal-data export lists the sites, never the session |
| `user_statuses` | The Focus or Away a person set in the console | Per person and organization: the state, when it ends and the line of text they wrote with it, up to 100 characters. Colleagues in that organization see it until it ends. An ended status stays until the next one replaces it, or the account or the organization is deleted | Telling colleagues when not to interrupt |
| `coding_accounts` | Personal Claude Code/Codex connections | Organization, owner, account label, consent generation and user-sealed API key or ChatGPT token pair | Owner-only metadata export; one disposable container per task; disconnect removes the platform grant, not the provider grant |
| `conversations`, `messages`, `tool_calls` | Every chat on every surface | The text people wrote, the model's answers and reasoning, tool arguments and results, which MCP connection served a call - the organization's or the person's own - and a rolling summary of long threads | The product's core function; history the person returns to |
| `content_reports`, `member_blocks` | [Reported messages](governance.md#reported-messages) and the blocks members set | The reporter, the author or agent reported, the reason, the reporter's note, the first 500 characters of the message (kept after it is removed), who decided and when; for a block, who blocked whom. Deleting either account deletes the block. Deleting the reporter deletes their reports | Moderation of what members and agents write |
| `coding_task_changes` | A coding-agent task at `edit` in a conversation | Changed files, display patch and a lossless base64 copy of the bounded patch (up to 256 KiB before encoding), file fingerprints, original workspace reference, capture isolation, revert job reservation, attempt time, failure paths and success timestamp | The task diff and safe revert; read with conversation access, revert with current edit access |
| `voice_calls` | Each connection of a [voice call](voice.md) | The caller's user id (none for a visitor), the agent, run, conversation and embed it belonged to, the provider and model, the provider's call id, the id of the vault key it was held with, the worker holding it, its heartbeat, start, end and hang-up times, its cost, seconds and guardrail hit count. **No audio and no transcript** - the call's words are ordinary rows in `messages`, each marked with a `turn_id` and, when the caller talked over it, `interrupted` | Hanging up a call whose process died, and counting the organization's monthly call minutes |
| `chat_files` | Attachments to a message | Filename, type, size, the extracted text (`parsed_content`) and the path of the bytes on disk | Answering about a file |
| `generated_media` | One row per image, speech clip or video an agent generated | The organization, the conversation it was made in where the run had one, the file's name, storage path and size - **not its content**, which is a file under `MEDIA_DIR` | Counting each organization's generated media against its quota, and deleting it with its conversation or after its retention period |
| `context_files` | Standing knowledge a builder wrote for agents | Whatever the author put there - and it reaches the prompt verbatim. See [Context files](context.md) | Instructions and facts an agent should always know |
| `datasets`, `dataset_cases` | Test cases for evals | Questions and answers copied from conversations when somebody chose "Add to dataset", a rated-down answer's comment as the case's note, and whatever an imported file held. Credentials are redacted before a case is stored. Each case also records whose words it holds - who asked, who wrote each earlier turn, whose comment is its note - which is never shown or exported and outlives the conversation. Erasing the person who asked anonymises the case in every version that holds it; erasing anybody else whose turn or comment it kept replaces that turn and the agent's answer to it, and clears that note. See [Datasets](datasets.md#personal-data) | Testing whether an agent got better |
| `spec_proposal_hunks`, `skill_proposals`, `context_proposals`, `authoring_requests` | The authoring assistant's proposed changes and its reports | Quotes, up to 600 characters each, from the runs it read: what people asked, what the agent answered, and the comments left with a rating. Erasing a person removes the quotes of their runs, and the quotes of their comments on other people's runs. See [Authoring assistant](authoring.md#every-quote-is-checked) | Showing why the assistant proposed a change |
| `skill_improvement_runs` | A session improving a shared skill | When an agent's own Improve handed the skill over, what it found: the problems and quotes from the runs it read. Erasing a person removes all of a session's handed-over quotes when they cite one of that person's runs | Starting a skill's Improve from what an agent's Improve found |
| `improvement_search_variants` | Variants of an agent's instructions or a skill's body an Improve search tried | Each variant's instructions and the reason for it, written by a model from the dataset's training questions and reference answers, so they can repeat what a case holds, and its score. Erasing a person whose words are in that dataset empties the text of every variant of every session on it and keeps the scores. It also empties the edits a search's winner brought to **Changes** and the text its check ran, keeping each edit's place and the check's scores and verdict, and a session still open on that search goes stale. For an agent's search, generated text also leaves accepted edits' Undo copies, and an open Changes batch is closed so erased edits cannot be accepted or undone. Text a person already took into an agent's draft, a skill or a version is its own and stays | Choosing the text an Improve search brings to **Changes** |
| `improvement_iterations` | One attempt of an Improve session | What the person who asked for the attempt told its helper (`note`). Erasing a person clears the notes of the sessions they started or last continued | Telling the helper what to try next |
| `rag_model_calls` | RAG model requests and responses, up to 16 MiB per exchange | Document text, pictures, queries, prompts, vectors, results and model usage. The Runs retention period applies. Deleting a linked run or source document removes its calls. | Inspect model activity and failures. The list omits the payload. Opening it checks organization, `runs:view` and access to the associated knowledge base. |
| `knowledge_searches`, `knowledge_gap_topics`, `knowledge_gap_members` | Every knowledge search an agent made in a run, and the misses grouped into topics | The query the agent phrased from somebody's question, the knowledge bases searched and how close the closest passage was. A search is kept, hit or miss, for as long as its run, so the runs class of [retention](governance.md#retention) reaches it. A topic copies no question: it holds a vector average of its questions and reads everything else from the searches. Its one text is the draft a model or a person wrote for it, checked for personal data and for numbers repeated from the questions before it can be added to the knowledge base, and it records who added it, with which document. A document added from a topic stays in the knowledge base when a person whose question shaped it is erased, because a person confirmed what it says. See [Knowledge gaps](knowledge-gaps.md#personal-data) | Showing which questions the knowledge base could not answer |
| `knowledge_gap_classifications` | Every answer a model read for knowledge gaps, with its verdict | Which answer, for which knowledge base, the verdict, the classifier's one-sentence reason and its run. It goes with the answer's conversation; the reason is cleared when the person who asked is erased, unless the answer's run is gone. A question read from an answer as a gap is a row of `knowledge_searches` holding the person's question. See [Knowledge gaps](knowledge-gaps.md#answers-and-comments) | Not paying twice to read the same answer |
| `knowledge_gap_eval_classifications` | Every failed eval answer an improvement session had a model read for knowledge gaps, with its verdict | Which answer run, for which knowledge base, the verdict, the classifier's one-sentence reason and its run. It goes with the answer's run, and when the case's copies in eval results are erased. A question read from such an answer as a gap is a row of `knowledge_searches` holding the case's question, which goes with them. See [Knowledge gaps](knowledge-gaps.md#answers-and-comments) | Not paying twice to read the same answer |
| `resource_last_uses`, `usage_aggregations` | When each agent, skill, knowledge base, MCP connection, channel bot, routine and watch was last used, and up to when that is current | The time of the latest use and the member who made it (`last_used_by_user_id`), and nothing of what was said or done. It is copied daily from runs, knowledge searches, tool calls, chat sessions, conversation reads and decided findings, which test, eval and Improve runs never add to, and it stays after run and conversation retention delete those rows. A search through the search API or a workflow's knowledge search step is written as it happens instead; one in a workflow run started through an external trigger names nobody. The member's id is cleared when their account is deleted, which erasure does; a channel bot's use names nobody. A call on a member's own MCP connection is kept under the organization it was made in, and `usage_aggregations` records when such calls began to be recorded. A row goes when its resource does | Housekeeping's "unused for N days" |
| `housekeeping_findings`, `housekeeping_keeps`, `housekeeping_snoozes`, `housekeeping_mutes` | [Housekeeping](governance.md#housekeeping) suggestions, the Keeps that answer them and the personal Remind me later and Never | A suggestion names its resource and the numbers behind it, and the owner of a personal resource such as a watch or their own MCP connection. A Keep records who decided and who revoked it, a reason and an optional free-text note; a snooze or a Never records whose view it hides. Erasing a person clears the notes of the Keeps they recorded and keeps the decision; deleting their account clears them as decider or reviser and removes their snoozes and Never choices and the suggestions about their personal resources. The audit entry for a Keep leaves the note out. Rows go with their organization | Suggestions to archive or delete, and a shared answer to them |
| `housekeeping_planned_actions` | [Automatic pauses](governance.md#housekeeping-auto-pause) housekeeping warned about, made or called off | The routine or knowledge base, when the warning went out, the planned day, when the pause was made and why a planned one did not happen, and for a base the sources it paused. Nobody is named; the warning itself is a notification. Rows go with their organization | Pausing what nobody uses, after a week's notice |
| `housekeeping_read_days` | The days somebody read a routine's or a watch's output, or searched a knowledge base | The resource and the day only - not who read it, and nothing of what was read. The daily copy of uses records each day from the conversations read, findings decided and knowledge searches, a search outside a run records its day as it happens, and the nightly housekeeping pass adds the day of the latest use as a fallback. It keeps 90 days and removes the days of a resource that is gone. Rows go with their organization | Housekeeping's "Runs more often than it is read" and "Synced more often than searched" |
| `run_skill_uses` | Which skills each run used, and by which agent | No text: the ids of the run, the agent, the skill and the skill version, and how the skill was used (opened, files read, a path in its workspace folder named). It goes with its run, so the runs class of [retention](governance.md#retention) reaches it. See [Skills](skills.md#which-skills-an-answer-used) | Showing which agents use a skill, and reading a skill's evidence |
| `case_scores` | What grading found about one run's answer to one case | A copy of the answer it graded, up to 8,000 characters; the judge's reasons and the quotes it could not find in the answer; a person's review decision and note, and who gave it. The decisions a person gave, and the answers kept from their runs, come back in their export (`GET /me/data/export`); erasing the person clears those answers, with the reasons and quotes that can repeat them. A visitor's answer on a surface the person published is not theirs, and is neither exported to them nor erased with them. Credentials are redacted before a score is stored, and the answer is shown only to a reader who may view the agent that gave it. See [Datasets](datasets.md#personal-data) | Deciding whether an agent's answer passed |
| `eval_runs`, `eval_run_arms`, `eval_run_cases` | What an agent answered to each case of an eval run | The answer and the arguments of every call it made - so whatever the case asked, and, for a case answered from a recording, what the conversation it was taken from returned; the draft spec a run froze. Deleted with its run, and a run with its agent or dataset. Erasing the person a case was taken from, or whose turn it held, clears the answers and calls recorded for it, trims the manifests of the agent's and the judge's runs to what the spec decided, and clears the arguments of the calls those runs held back; the runs themselves stay. See [Eval runs](evals.md#what-a-run-keeps) | Comparing an agent's versions |
| `case_generations`, `case_proposals` | Drafts from the case generator, waiting for a decision | Paraphrases of questions people asked an agent, passages of its documents, and the links back to them. Credentials are redacted before a draft is stored. A decision deletes the draft. See [Datasets](datasets.md#generating-cases) | Proposing test cases a person accepts or dismisses |
| `case_key_drafts` | Keys the key extractor listed from a case's reference answer, waiting for a person | Labels and values copied from the reference answer, and the run that listed them. Deleted once used or dismissed, replaced by the next draft for the case, deleted with its dataset, and deleted when its case is anonymised. A draft nobody acts on is deleted by the daily `expire-case-key-drafts` job 7 days after it was requested. However its draft goes, the extractor's run forgets the reference answer and keeps only its cost. See [Datasets](datasets.md#checks) | Filling a case's keys check |
| `key_coverage_reports` | Which of a dataset's keys none of an agent's sources holds, one report per agent and dataset | Key labels, a verdict for each, the names of the sources that hold it, a sentence on why that may quote a source, and the run that judged it. Never a key's value. Replaced by the next report for the pair, and deleted with the agent, its version or the dataset. See [Datasets](datasets.md#key-coverage) | Showing which facts an agent cannot find |
| `artifacts`, `artifact_versions` and their files | Pages agents published - reports, dashboards | Whatever the page shows, which the run built from what it could read; the owner, the run that wrote each version and, when one is on, the public link's key, its settings (a password as a bcrypt hash) and how often it was opened - a count and a time, nothing about the visitor. See [Apps](artifacts.md) | Sharing a result under a stable link |
| `virtual_table_records`, `virtual_table_record_history`, `virtual_table_receipts`, `virtual_table_outbox` | The rows of a [Virtual Table](virtual-tables.md) and the trail of every change to them | Whatever the organization put in its cells, which can be personal data. The current values (records); the whole record on a create and a delete and only the cells that changed on an update (history); the whole record as a keyed write returned it, or a batch result including refusal details (receipts); the ids and external id of each created record (outbox, no values). A record delete removes only the current row: history and receipts keep the values until the daily retention sweep removes them, receipts after 24 hours, dispatched outbox rows after 3 days and history after 365 days, all deployment settings. Deleting an account removes its receipts and clears it as the actor on history; removing a group, a project or an account purges its task board's table with its record and batch receipts. The upgrade erases older batch results without a recoverable table association, retaining keys until expiry to prevent repeated writes (see [Safe retries](virtual-tables.md#safe-retries)); deleting the organization removes all four | Typed records for agents and workflows, safe retries of a write, and the hand-off of a created record |
| `record_comments` | Comments on a [table record](virtual-tables.md#comments) and their replies | The Markdown its writer typed, which can hold personal data; the member it was written as and who or what wrote it, by name; the names of the members it mentioned. Readable by anyone who can view the table. Comments go with their record, their table and their organization. Deleting an account keeps what it wrote but names a former member as the writer, here as on records and their history, and drops it from comments' mentions; a name typed into a comment's text stays | Discussing a record where its readers work |
| `virtual_table_triggers`, `virtual_table_trigger_revisions`, `table_trigger_admissions` | A table's [triggers](virtual-tables.md#triggers), every configuration each has had, and what each decided about a created record | The member a trigger runs as; its filter values and mapping keys, which can hold personal data if a builder typed some (a filter on an email address). A decision holds a status, a coarse reason and the run it started, never the record's values. No retention class sweeps them: they go with their table and trigger, and deleting an account clears it as the member, after which the trigger starts nothing | Running a workflow when a record is added |
| `artifacts`, `artifact_versions` and their files | Pages agents published - reports, dashboards | Whatever the page shows, which the run built from what it could read - or, for a page bound to table data, its page queries (table, filters, sort, limit and columns, each resolved to ids) with the records themselves read at view time with the page owner's access and never stored in the page; per version, who published it and the owner's consent to share its data (a fingerprint of the queries, the owner's membership and when) and the page's public data consent (who confirmed it, the owner's membership, when); the organization row holds the `public_live_data` switch; the owner, the run that wrote each version and, when one is on, the public link's key, its settings (a password as a bcrypt hash) and how often it was opened - a count and a time, nothing about the visitor. See [Apps](artifacts.md) | Sharing a result under a stable link |
| `agent_memory_files` | Notes an agent wrote about a person or a group chat | Whatever the agent decided was worth remembering, keyed to `person:<user_id>` or a chat room | Continuity between conversations |
| `memory_claims`, `memory_scope_state` | Facts, preferences and decisions an agent recorded, and each memory scope's bookkeeping | The statement and its subject, who said it, the run and conversation it came from and, for a decision, the situation, the choice and its outcomes - keyed to `person:<user_id>`, a chat room, a project or the organization. `memory_scope_state` holds only a scope's revision and when it was last consolidated | Continuity between conversations |
| `memory_objects`, `memory_claim_revisions`, `memory_claim_evidence`, `shared_memory_notes` | Business identities, dated memory and explicitly published notes | Object names and identities, claim status and validity changes, up to 300 characters of a verified user message per evidence entry, and reviewed note copies. Evidence follows deletion of its message or claim and a shared note follows deletion of its personal source | Auditable personal, group and organization memory |
| `memory_mail_sources`, `memory_mail_events` | Verified workflow evidence | Delivery reference, source authority, accepted excerpt and timestamp. New Gmail observations require current mailbox authorization. Stored excerpts and facts follow memory access, retention and deletion rules. Removing the workflow exposure removes dependent evidence and leaves independently published claims. | Deadline history and Inbox changes |
| `personal_context_cache` | Private, rebuildable work-index checkpoints per membership | Source-linked quotes, bounded digests, deletion markers and a reading fingerprint; rechecks source access before reuse and export. Memory erasure removes these rows; membership deletion cascades. Model-call manifests follow the existing erasure and retention contracts | Incremental personal assistance without rereading unchanged history |
| `rag_documents`, `knowledge_bases` and one vector table per collection | Uploaded and synced documents, their chunks and embeddings | The document text and its vectors, the file's original path in the source | Retrieval |
| `rag_image_descriptions` | What the image-description model said about each picture of a document, kept as each answer arrives | The description text, the picture's SHA-256, the model and a hash of the prompt and settings; no picture bytes. Deleted with its document, knowledge base or organization | A retry or reindex of the same document does not pay for the same pictures again |
| `rag_document_pictures` and their files | The pictures whose descriptions were indexed, stored so an agent can open them | The picture's bytes as found in the document, its SHA-256, media type and page. Deleted with its document, knowledge base or organization | An agent's `view_picture` tool shows the model and the chat the picture a search result describes; the copy it shows is kept with that conversation's generated media and deleted with the conversation, not with the document |
| `agent_runs`, `tool_approvals`, `run_manifests` | What each run cost and did | The system prompt and last request handed to the model, tool arguments awaiting approval, the deciding person and their note. Beside the arguments, `tool_approvals.context` holds the names a parked call's ids stand for - a view's and a table's name, never a record's contents - resolved as the run's person when the call parked. It is kept with the approval row, after the view or table is renamed or gone, and read by whoever may decide approvals, whatever their own access to that table. A memory-maintenance run's manifest also holds up to 8,000 characters of the conversation it read and the facts it drew from it, and a daily briefing's the person's notes and requests it read; erasing the person's memory trims both to what the spec decided A routine run that finished with an answer also stores `answer_fingerprint`, a SHA-256 hash of that answer and never its text; it goes with the run, so run retention removes it. | Budgets, approvals, run history |
| `routine_deliveries` | Durable [resumed routine handoffs](governance.md#resumed-routine-answers) | Final answer text, owner, organization, source run and routine, destination and delivery status. Included in the owner’s bounded personal-data export; deleted with the owner or source run and therefore subject to run retention | Retry console delivery without another model call or duplicate message |
| `routine_device_waits` | Pending local routine activations | Owner, organization, routine and device IDs, task fingerprint, unconsumed event context, status and bounded dispatch-failure count. Owner-scoped bounded export; started/cancelled context cleared immediately; finished rows follow run-history retention; user, organization and routine deletion cascade | Wait for the exact approved computer without model calls or replaying started work |
| `workflow_runs`, `node_runs`, `node_attempts`, `workflow_events`, `dispatch_outbox`, `resource_refs` | Each run of a workflow, every node's attempts and the run's event stream | The account the run acts as, and for a run started from a [page's action](artifacts.md#actions) the page and its version number; each attempt's result, which holds whatever the node produced from the data it was given; a failure's code and message; the file and table references a graph bound. While a Python with actions step waits, its node run stores an interpreter checkpoint that includes script variables and may contain personal data. A step's [quick log](workflows.md#quick-log) line in `workflow_log_entries` can hold its output and input: a new quick log writes the output by default. Workflow history, log lines and files follow `run_retention_days`. The sweep keeps active retry sources, called runs still needed by a live caller, and file producers referenced by retained consumers. For workflows with Python with actions, the sweep also keeps the original run, its outputs and files while a non-succeeded retry is retained, so a retry can check earlier action results before repeating a write. Another retry can extend that retention. Deleting a workflow explicitly can still remove its history. | Running a workflow to completion across restarts, and showing its history |
| `workflow_approvals` | The requests a workflow's [`human.approval`](reference/workflow-nodes.md#human-approval) steps raised | The step's title and details, the proposal bound to it and the approved final text (content, in plaintext), the ids of the named approvers, the deciding person and their note, and how much of the proposal the approver changed (`edit_ratio`, a number between 0 and 1, never text). Deleted with the run | Letting a person approve, reject or edit what a workflow is about to do |
| `workflow_files` | The files a workflow run's steps stored - downloads, written files, rendered pages, transformed images, a script's output, and the attachments of a Gmail or Outlook message that started the run | Whatever the file holds, which can be personal data, and its name. The bytes live under `MEDIA_DIR` or the object store. Workflow history and files follow `run_retention_days`. The sweep keeps active retry sources, called runs still needed by a live caller, and file producers referenced by retained consumers. Deleting a workflow explicitly can still remove its history. | Handing files from one step to the next, and downloading them from the run |
| `app_tasks`, `app_task_events` | [App tasks](artifacts.md#app-tasks): one piece of work through an App, and its history | The task's title, the answers its page saved, who created it, and every event: who added or removed which file, which runs were submitted, what was delivered or why not. Kept until the task is deleted; deleting its Project or its App deletes it. | Continuing work through an App between visits, and showing who did what |
| `app_task_files` | A task's own copies of the files it was given and, for a personal task, the files its runs delivered | Whatever the file holds, and its name. The bytes live under `MEDIA_DIR` or the object store, under `app-tasks/`. All of it stays until the task is deleted, unless an operator sets `APP_TASK_SCRATCH_DAYS`: then the input copies of a task nobody touched for that many days are removed. A Project task's results are the Project's files. | Handing a task's files to its runs, and opening what they delivered |
| `workflow_exposures`, `workflow_webhook_deliveries` | A workflow's webhooks and schedules, and every webhook delivery it admitted | The member each runs as, a schedule's input, a webhook's signing secret sealed in the vault, and each delivery's id beside the run it started. They go with their workflow and organization, and the member is cleared when the account is deleted | Running a workflow from outside the console exactly once per delivery |
| `agent_triggers` | Scheduled and event-driven runs | The prompt and the event source's configuration and filter | Running an agent without a person |
| `app_admin_audit_logs` | Who changed access or spent money - the organization trail and the deployment admin's share one table | Actor, impersonator, IP address, the action and a `details` map. The map mostly names fields, but some entries hold values: the impersonated account's email, the email of an account an admin deleted, the full name of a member removed from Housekeeping (never their email), a publish note. A sign-in entry holds the address it came from: the person reads their own account's entries, and an organization's Owners read their members' without addresses or details | Accountability. See [Governance](governance.md#audit) |
| `notifications`, `notification_deliveries` | Every notification addressed to somebody, and its email delivery. A row is written even when the recipient has turned every channel off for that event - it is what stops the same occurrence being written twice - and is simply never shown or sent; only the delivery row is conditional | The recipient, a pre-rendered summary (never a raw comment or secret value) and the typed variables an email re-renders from; a delivery row adds its channel, status, attempts and a sanitized failure reason - never the provider's own error text. An approval request also keeps, for its first three parked calls, what each does, its tool, the account it acts as, the delegate that asked, and short excerpts of the arguments its email quotes, beside the name or email of the person whose run it is. An approval asked by an unlinked chat account keeps that display name or handle in the summary and the variables. Both stay until the notification retention sweep removes the row - deleting the identity does not reach it | Alerts a person reads once, unattended. See [Governance](governance.md#alerts) |
| `notification_preferences`, `announcements` | Per-event channel toggles, and an app admin's own broadcasts | A user id per toggle; a broadcast's sender, its body and the organizations and role it was addressed to - never the resolved recipient list, which is reconstructable from `notifications` only until that row ages out under [the notification retention sweep](governance.md#alerts) - after which the audit entry behind it keeps a count, never the recipients | Opt-out, and the composer's own record |
| `notification_routes` | Your explicitly selected private chat for a platform in one organization | User, organization, private session and authorization-generation IDs; no credentials or message body | Opt-in channel notifications. Replacement revokes queued routes. Included in your export; deletion of the person, session or organization removes it |
| `embed_visitors`, `channel_identities`, `channel_sessions` | Strangers on a hosted page and people on Slack, Teams, Telegram, Mattermost, Discord, WhatsApp or Feishu / Lark | A random visitor key; a platform user id, username and display name; the chat id. For a WhatsApp sender, the business-scoped user id, the profile name they chose and, as their label, the WhatsApp username when they have one, otherwise their phone number masked as `•••• 1234`. For a Feishu or Lark sender, the app-scoped open ID within its edition, app and tenant, and no name | Resuming the right thread. For an unlinked asker, the display name or handle is also shown in the approvals queue, its CSV export and the approval email, to the people who decide |
| `whatsapp_customers`, `whatsapp_held_runs` | WhatsApp customers who wrote to a bot, and the runs whose answers wait for them | The business-scoped user id, when they last wrote (Meta's time), when Meta last refused a message as outside the 24-hour window, when they were last told an answer is on its way, and what waits for them: the ids of the runs and of the saved answers, and the key of a fixed notice (pointers and keys, never the text). The phone number is stored only for a sender the bot admitted as a stranger on a [public line](channels.md#whatsapp-public-line), as digits, and is cleared when that sender links an account; a sender linked to a member has none. No message text. They go with their bot, organization or run, or when somebody uses [Forget this customer](#whatsapp-customers) | Knowing whether WhatsApp's [24-hour window](channels.md#whatsapp-late-answers) is open, and what is still owed |
| WhatsApp delivery jobs in `background_jobs` | Verified webhook batches and closed-window statuses | Message text, sender metadata, media identifiers and the bot/organization/customer identifiers needed by the worker; no downloaded media bytes or provider credentials. Retained locally under job retention; customer erasure deletes non-running copies | Restart-safe inbound delivery, distinct from the OAuth bridge |
| `message_ratings` | Thumbs and comments on answers | The rater and their comment | Quality review |
| `suggestions` | What the [proactive work](governance.md#proactive-work) proposed to a person, and whether they took it | The person, a title and a line of detail drawn from their recent requests, the routine prompt or profile it would set, and a key that stops a dismissed proposal being made again | Proposals the person decides on |
| `watches` | What a person asked the [proactive work](governance.md#proactive-work) to watch in their own connections | The person, which of their connections, what to look for and leave out in their own words, how often and when it last looked | Watches the person sets up |
| `ml_service_calls` | Every call to the [ML services](ml-services.md), and every transcription: dictation, a channel voice message, the API, a visitor's dictation on a hosted page or a widget | The organization, who asked, which service, byte and unit counts, the duration and how it ended; for a transcription also the provider and model, the id of the vault key it was sent with, where it arrived, the agent and channel bot it was for and the recording's length. A channel voice message's row names the person the sender's account is linked to, and nobody for an unlinked sender. A visitor's row names nobody - not the visitor, who has no account, and not whoever published the page. Deleting the person, the agent, the bot or the key clears the link and keeps the row - **none of what was submitted and none of what came back** | Usage reporting, and an operator's view of an integration that is failing |
| `agent_workspaces`, `sandbox_operations` | Files an agent worked on and the log of what it ran | For the `state` backend the files themselves, as JSON, and a SHA-256 digest of each; for a container the session id and every command, target and result summary | The sandbox. See [The sandbox](sandbox.md#what-was-done-in-one-and-where-that-record-lives) |
| `organization_secrets`, `model_profiles`, `mcp_connections`, `channel_bots` | Credentials and where they point | Sealed ciphertext only, with a hint; the provider, model and `base_url` in clear | Reaching providers. See [Secrets](secrets.md) |

Deleting a conversation also deletes its stored coding-task change sets (`coding_task_changes`).

A case copied from a conversation keeps its text visible only to readers with `runs:view` or access to that source conversation. Other readers see metadata and a masked placeholder, in the latest and historical versions and in CSV/JSONL exports. A missing source stays masked. A reader cannot edit masked text; metadata edits do not reveal it. Evals still execute the full stored revision.

Review answers, reviewer notes and grading evidence need `runs:view` and access to the answering agent. Without either, the outcome and status remain visible but answer text, reasons, rules and quotes are removed. Before Add to dataset copies another person's private conversation, the dialog names its owner and warns that dataset readers who can read runs will see its text.
`workflow_node_spend` retains direct decision and embedding fees after execution history is deleted: organization, attempt UUID, cost, partial-cost flag and timestamps. It holds no prompts, results, files or member identity. Agent fees remain on `agent_runs` and are not counted twice. Historical usage that was never recorded cannot be reconstructed.

`messages.search_vector` is a full-text index over the same content, and
`conversations.summary_messages` is a model-written compression of it. Both
are copies of the chat and go with it.

### Generated media

An image, a speech clip or a video an agent generates is a file under
`generated_<org>/` and a `generated_media` row naming it. The row records the
organization, the conversation where the run had one, and the size - so the
organization's total is bounded by `GENERATED_MEDIA_QUOTA_MB` (5120), checked
before each paid generation call. Every file counts, including one made with no
conversation: a preview or a test run, a channel `/btw` aside, an API run that
names no conversation, or a file whose conversation was deleted by a path that
left it behind.

The file is deleted with its
conversation, with the account whose conversation it was, by the daily
`sweep-generated-media` job once it is older than
`GENERATED_MEDIA_RETENTION_DAYS` (90) even while its conversation is still
there, and by prefix with its organization. 0 turns either bound off. A file
with no conversation is nothing a member could delete to free the space, so the
same job deletes it after 7 days, whatever `GENERATED_MEDIA_RETENTION_DAYS` is,
0 included. A link to it - in a channel reply or an API response - stops
working then.

Deleting a conversation, an account or an organization removes the rows in its
own transaction and queues the unlink of the bytes as a background job in that
same transaction, so the bytes go only if the rows do, and a restart after the
commit does not lose the unlink. That job retries a prefix the store will not
remove whole - an organization's - and a single file of a deleted conversation
or account that the store refuses, because nothing else could find those bytes
again. A file the store still refuses after the job's last attempt stays under
`generated_<org>/` with no row until its organization goes, and the report
below counts it.

The sweep deletes a
file first and its row only once the file is gone; a file the store refuses
keeps its row, and the next sweep tries it again.

Files generated before the table existed have no row. They are still served, but
they are not counted against the quota and the sweep cannot see them: they go
with their organization, or by hand, and the data-protection report counts them
among the files with no row.

### Outside the database

| Store | Holds | Deleted when |
| --- | --- | --- |
| `MEDIA_DIR` on the API host (`media_data` volume) | Chat attachments under `<user_id>/`, avatars, embed logos, the images, speech and video agents generated under `generated_<org>/`, and a temporary copy of each document under `_rag_tmp` while it is parsed | A document is deleted through the product. Its parse copy under `_rag_tmp` goes when its ingest job ends - indexed, refused, its document gone, or failed on its last attempt - and when the document is deleted; the hourly `sweep-rag-scratch` job removes one whose document is gone or no longer processing, and is what clears the copies earlier releases never removed. A chat attachment's bytes are unlinked after the commit that deletes its conversation or its owner. A generated file goes with the conversation it was made in, after `GENERATED_MEDIA_RETENTION_DAYS` (90) whatever became of the conversation - after 7 days when it has no conversation - and with its organization; see [Generated media](#generated-media). See [What deletion reaches](#what-deletion-reaches) |
| `SANDBOXD_WORKSPACE_ROOT` on the sandbox host | The files of every container-backed workspace | The conversation is deleted, or `SANDBOXD_WORKSPACE_TTL` sweeps them; unset, they are kept indefinitely. See [How long anything survives](sandbox.md#how-long-anything-survives) |
| `subscription_accounts` volume on the `subscription-gateway` service | Each person's [subscription account](models.md#subscription-accounts) sign-ins - the provider's tokens, the account email - and that person's process keys, one directory per person per organization | The person disconnects the account. A background job removes the directory when the person leaves the organization, when their account is deleted and when the organization is deleted |
| Redis | Rate-limit buckets keyed on the caller - for a public surface that is the **plain IP address**, in the key, for the window's TTL; trigger and channel deduplication keys; OAuth exchange state; staged invitations; a browse's live view - its latest screenshot, its steps, and what the person holding it clicked and typed until the browse reads it; a person's replayable browse steps - the addresses and labels of what their finished browses pressed, never what they typed; who has the console open in each organization - a member's id and the time of their last heartbeat, so colleagues see them as available; who has each table open - a member's id, a random id for their browser tab, the record and column they are on and the time they last said so; when the meeting a member's connected calendar says they are in ends - only that time, never its title, place or attendees | On expiry: a live view an hour after the browse's last frame, replayable steps a fortnight after the task was last done, a staged invitation 30 minutes after it was last read - the sign-in pages read it while open, for at most the day its cookie lasts - console presence five minutes after the person's last open console closes, a table's viewers three minutes after the last of them said they were there, a meeting's end when the meeting ends or 15 minutes after the calendar was last read, whichever is first, everything else within minutes |
| [Reusable event sources](triggers.md#reusable-event-sources) | The full authenticated JSON body, delivery ID and routing metadata in PostgreSQL, even when no subscriber is active. A member with source-use access can inspect retained request data or capture one sample in Redis. | The sample expires after ten minutes. The retention sweep clears bodies and routing headers after `BACKGROUND_JOB_RETENTION_DAYS` once no dispatch is pending; delivery IDs and dispatch records remain until source deletion |
| `background_jobs` in PostgreSQL | Each background job's payload, its last error - the exception's type and where it was raised, with a message only when the platform wrote it - and an asynchronous API run's answer | The retention sweep removes a finished job after `BACKGROUND_JOB_RETENTION_DAYS` (14). Payloads are ids and paths, with three exceptions: a **retire-Dropbox-grant job** holds the replaced or deleted Dropbox refresh token, sealed by the vault, until the job ends, and then blanks it, an **event-triggered fire's `event_context`** - the sender, subject and body of a Gmail or Outlook message with its message and thread ids, a GitHub issue, a webhook payload - and an **asynchronous API run's prompt and answer** travel in the job until then. The worker's logs pass the same redaction filter as the API's |
| Logfire, when configured | Traces of every run | The provider's retention. Today a trace carries the full prompt, output and tool arguments - see [Traces](#traces) |
| Your SMTP relay | Invitations, magic links, approval requests, budget alerts, usage reports, and the [notification inbox's](governance.md#alerts) own mail - a run finishing or failing unattended, a document's ingestion completing or failing, a security event or configuration change, an admin's own broadcast - and the subject and text of a workflow's [`email.send`](reference/workflow-nodes.md#email-send) step, to whatever addresses it was given | Whatever the relay keeps. Approval mail names the agent and, for up to three parked calls, what each does, its tool and the account it acts as. To a recipient who may decide it - `approvals:decide`, or the run's own person for their own platform call - it adds a link, whose run it is, and excerpts of the arguments: where the call goes and the one that says what it is about, each cut at 140 characters, with credentials the redactor finds replaced and nothing quoted from an argument named like a credential, a field the capability marks private or a bare id. Anybody else gets no arguments and no name. For a call asked by an unlinked chat account it also names that account's display name or handle and the bot |
| Backups | A `pg_dump` is the whole database; the media volume is the files | Your backup expiry. Erasure never reaches a backup already taken - see [Backups](deploy.md#backups) |

## What leaves the deployment

Nothing leaves unless a row or a setting names a destination, with one exception:
[deployment diagnostics](#deployment-diagnostics) are on by default. This is the
complete list of destinations, with the configuration that decides each.

The phone app also asks each person to agree before their messages go to the
chat model. The prompt names the providers and models the organization
configured, and the time of the agreement is stored on the account
(`users.ai_processing_consented_at`). The web console and the desktop app do not
ask: the deployment's own terms with its members cover them.

| Destination | What is sent | Decided by | Location and terms |
| --- | --- | --- | --- |
| The diagnostics collector | Installation health, coarse usage counts, counts of failed runs, jobs and ingestions by closed category, and a pseudonymous activity signal sent by each browser or app; no prompts, conversations, file names, account names, email addresses or provider keys | `DIAGNOSTICS_ENABLED` (default `true`) and `DIAGNOSTICS_COLLECTOR_URL` | `https://analytics-agenticos.testapp.ovh` by default; [what is sent](configuration.md#diagnostics) |
| The chat model | The conversation so far, attachments pasted or described - a credential typed or pasted into either is sent as typed unless the agent's guardrail clears secrets from the question ([guardrails](reference/capabilities.md#guardrails)) -, retrieved chunks, tool results; once a night, for the [proactive work](governance.md#proactive-work), a person's recent requests (only the prompts that passed the agent's input guardrail; a prompt it redacted is read unredacted, [#2655](https://github.com/vstorm-co/agenticos/issues/2655)), their profile and what their agent noted about them | A [model profile](models.md#a-model-profile): `provider`, `model`, `base_url` and a sealed key. Twenty-seven providers; `ollama` and `litellm` are keyless and reached at an endpoint you host, and `openai`, `anthropic`, `google`, `huggingface` and others accept a `base_url`, so an EU endpoint or a gateway is a field, not a fork. An `openai` or `azure` profile on the Responses API sends `store: false`, so the provider keeps no stored, retrievable response unless the profile sets `openai_store`; OpenAI's abuse-monitoring retention still applies unless the account has zero data retention | The provider's. Verify per profile |
| The case generator's model | The tested agent's instructions, skill excerpts and tool descriptions; passages of its knowledge-base documents; the questions people asked it, with the comment left on a rated-down answer. Credentials are redacted from the passages and questions before they are sent | The generation model configured on the dataset, only when a person with `datasets:edit` starts a generation. Conversation sources additionally require `runs:view`. | The provider's. Verify per profile |
| The key extractor's model | A case's whole saved reference answer, which may have been copied from a person's conversation | The generation model configured on the dataset, only when a person with `datasets:edit` who may read the case's text asks for its keys | The provider's. Verify per profile |
| The source coverage agent's model | The labels of a dataset's keys - never their values - and, from each of the agent's sources the person who asked may see, knowledge-base passages found for each label, the passages of context files and skills that name a label, and the names and descriptions of MCP tools | The generation model configured on the dataset, only when a person who may edit and run the agent asks for a coverage report | The provider's. Verify per profile |
| The embedding model | Every chunk of every document in a collection, every retrieval query, and again the queries that found nothing, when [knowledge gaps](knowledge-gaps.md#topics) group them | Per collection, and only there: `embedding_provider` (`openrouter`, `openai`, `ollama` or `openai_compatible`, from the catalog) and, for the first two, the vault key `embedding_secret_id` that pays. There is no deployment-wide embedding key; a keyed collection without one refuses to index or search. `ollama` is keyless and reached at the service connection the collection names (`embedding_endpoint_id`), a host you run; `openai_compatible` is reached at a connection too, an endpoint you register, with the connection's own optional vault key | The provider's, or your own host. [A permanent choice](choosing-models.md#embeddings-are-a-separate-permanent-choice) |
| LlamaCloud | The whole document | A collection whose `pdf_parser` is `llamaparse`; it must name a vault key (`llamaparse_secret_id`), there is no deployment key. A `.docx` goes there too, since the chosen parser reads every format it claims. The default `pymupdf` parses in the worker | LlamaCloud's, if used |
| A Docling Serve | The whole document | A collection whose `pdf_parser` is `docling`; it must name a service connection of the *Document parser* kind. Its key, if it has one, is a vault secret sent as `X-Api-Key` | The host the organization registered - normally its own; the platform does not restrict a connection to private addresses, so verify each |
| An OCR server | Rendered pages of a document | A collection whose `pdf_parser` is `liteparse` **and** whose `ocr_endpoint_id` names a service connection; with none, OCR runs in the worker | The host the organization registered - normally its own; the platform does not restrict a connection to private addresses, so verify each |
| An image-description model | Images inside documents | A collection's `image_description_model` | That model provider's |
| Web research | The agent’s search query and, for Keenable, the optional research objective | `web_research.method` on the spec: `duckduckgo` (no key), `tavily`, `brave`, `exa` or `keenable` (a `search` secret each), or `native`, where the chat model provider searches | The search vendor's, or the model provider's |
| GitHub, for skills that [follow a public repository](skills.md#following-github) | The repository's, branch's and files' names, asked for from the server's address; nothing about the organization or its people | A person with `skills:create` who imports a skill from GitHub, and then once a day until it is unlinked | `api.github.com` and `raw.githubusercontent.com`, GitHub's |
| Web fetch and the web browser | The URL; for the browser, what it types into the sites it opens | The capability on the spec; the browser also needs a CDP endpoint on `BROWSER_CDP_ALLOWED_HOSTS`, empty by default | The site fetched; the browser host and the sites it opens |
| An agent's browser proxy or hosted browser | Everything the browser loads and sends, the way the browser in the deployment otherwise would - pages, form contents, cookies, sign-ins - plus the proxy's or the service's own record of it | `browser_use.connection` on the spec (#2130); `built_in` by default | The proxy, or the hosted browser service (Browserbase, Steel or another), under the organization's own contract with it |
| The web browser's steps | Every step of a browse goes to the agent's own model: the page's URL, its title, the labels of the elements in view and up to 4,000 characters of its visible text, plus a screenshot when `vision` is on - which may be the contents of an internal system. What a field holds is not repeated: the element table says only that a field is filled | The `browser_use` capability on the spec | The agent's model provider, as for the conversation |
| Computer use | Every screenshot of the desktop goes to the agent's own model, and may show anything open on it; none is stored with the run. The actions, including the text the model types, go to the desktop | The `computer_use` capability on the spec, with a sandbox connection for a desktop in the sandbox; a daemon desktop needs its host on `COMPUTER_DAEMON_ALLOWED_HOSTS`, empty by default, and the organization's token for it in the vault | The agent's model provider; the agent's sandbox connection, or the `computerd` host the operator runs |
| Local coding agents | The task and code Claude Code or Codex reads on the person's computer | `coding_agent.runs_on: this_computer`, a full-access folder grant and native launch confirmation. The local agent controls its own model, endpoint and sign-in; the deployment does not select them | Directly from that computer to the provider or gateway configured in the local agent. The data-protection report distinguishes this path from sandbox execution |
| The sandbox, outbound | **Anything in the workspace, to any host** - the `workbench` runtime has a network, a shell and `curl` | The `sandbox` capability and a runtime with `needs_network`; command approval gates what runs, not where it connects | Wherever the command went. Egress control is the sandbox host's firewall, not a setting here |
| The knowledge-gap drafter's model | A knowledge gap's newest questions (up to 20): what each person asked, what the search returned, the answer they got and readers' comments, with e-mail addresses, phone, card and account numbers and order-like numbers taken out first - names are not; and the context files of the topic's agents that the person drafting may read | Only when a person explicitly requests this operation with access to the knowledge base, a runnable model and budget. | That model provider's |
| The knowledge-gap classifier's model | A knowledge base's recent answers (up to 100 a check), or an improvement session's bad answers: what each person asked, the answer they got and thumbs-down comments, with the instructions and the context files of the agent that answered that the person checking may read | Only when a person explicitly requests this operation with access to the knowledge base, a runnable model and budget. | That model provider's |
| An MCP server | Tool arguments and results, an agent's or a workflow's [`mcp.call`](reference/workflow-nodes.md#mcp-call) step's | `mcp_connections.url`, per organization or per person | The server's operator |
| Google Workspace and Microsoft 365, through a server you run | What an agent's or a workflow's `mcp.call` step asks for - search terms, message and thread ids, reply text, event details - sent on to Google's or Microsoft's APIs by your own server, which also holds the signed-in tokens | An organization or personal connection made from the `google-workspace` or `ms-365` catalog entry | Your server, then Google or Microsoft |
| Microsoft Work IQ | What a tool call asks for, and the answer, in Microsoft's hosted service; it bills in Copilot Credits | A connection made from the `work-iq` catalog entry | Microsoft's |
| A host on your own network | Whatever a workflow HTTP step, a connector, an A2A call or an MCP connection sends there | `OUTBOUND_PRIVATE_ALLOWLIST`, empty by default; `MCP_ALLOWED_HOSTS` for MCP alone | The host you list. Every account of every organization can reach every port on it |
| A virtual terminal's services | The commands the agent runs against each mounted folder, and what it writes there; what it reads comes back to the agent's model | The `mirage` capability's folders on the spec: a service, its options and a vault secret or a [connected account](secrets.md#connected-accounts). A typed host must be in `MIRAGE_ALLOWED_HOSTS` | Each mounted service's - Google, GitHub, Notion, your own database or server |
| Logfire | Spans for every request and run | `LOGFIRE_TOKEN` deployment-wide; an `observability` token on a spec, or `logfire_token_secret_id` on an environment, redirects those runs to another project. `LOGFIRE_BASE_URL` picks the US or EU deployment. Unset everywhere, nothing is sent | Pydantic's, US or EU |
| Speech to text, image generation | A channel voice note, a recording dictated in `/chat`, or an anonymous visitor's recording on a hosted page or a widget; the prompt | The provider a recording resolves to - the bot's own pair, the agent's override, or the organization's default, which a bot inherits unless switched off - sent with the vault key named beside that pair - an API key for `groq`, `mistral` or `openai`, organization-visible at the organization and on a bot; for dictation in `/chat`, also the organization's engine set to `server`, and for a page or a widget its own `dictation: server`. A profile for `google` or `openai` for images. A dictation's audio is not stored here. With `browser` on a page or a widget, the visitor's browser sends the audio to its vendor and none of it passes through this deployment | The provider's, or your own host for images; for `browser`, the browser vendor's |
| A realtime voice provider | During a [voice call](voice.md): the caller's audio, the agent's instructions and tool definitions, tool results, and the conversation's earlier turns as text when a call starts or reconnects | The agent's Voice section: `provider`, `model` (or an Azure deployment) and the vault key `secret_id`, published; with no Voice section the agent takes no calls. Over WebRTC (OpenAI) the audio flows between the browser and the provider directly; over the relay (Azure, Gemini, xAI) it passes through this deployment without being stored. No audio is kept here, and the session keeps transcripts only | The provider's |
| Text to speech | The text to be spoken, and any direction on how to speak it | The `text_to_speech` capability's `provider`: `openai`, `elevenlabs` or `google`, with the binding's key | The provider's |
| Video generation | The prompt, and any starting image | The `video_generation` capability's `provider`: `google`, `byteplus`, `xai`, `alibaba` or `giky`, with the binding's key. `google` stores the interaction (`store: true`), because Gemini delivers a clip by address only from a stored one; the other four are not asked to. `giky` uploads a starting image to Giky's temporary storage, which keeps it for 24 hours by default, because a task takes an image only by address | The provider's |
| Slack, Teams, Telegram, Mattermost, Discord, WhatsApp (`graph.facebook.com`; media is fetched from `lookaside.fbsbx.com`), Feishu / Lark (`open.feishu.cn` or `open.larksuite.com`, by the bot's edition) | The agent's replies and files; a new member's email address, to find them for a [welcome](channels.md#a-welcome-for-a-new-member) in Slack, Mattermost or Teams | A `channel_bots` row with its token in the vault | The messaging vendor already holds the chat |
| Google sign-in | Nothing outbound; Google returns the email, name, picture and account id | `GOOGLE_CLIENT_ID` | Google's |
| Your SMTP relay | The mail above, and a workflow's [`email.send`](reference/workflow-nodes.md#email-send) text, to the addresses its builder chose | `SMTP_HOST`, `SMTP_TLS` | Yours, then each recipient's |

Sync connectors run the other way: a Google Drive or S3 source pulls documents
**in**, authenticated by a `connector` secret, and from then on the documents
are the deployment's copy and follow the rules above. The people who can read
what a source ingested is
[a decision the source row makes](file-processing.md#who-ends-up-able-to-read-what-a-source-ingested).

## Table data shown on a page { #table-data-on-a-page }

A published [page](artifacts.md#live-data) can show records from a table, and those
records may be personal data. This is **a flow inside the deployment, from the
page's owner to everyone who can open the page** - not a destination outside it - but it
bypasses the table's own access control, so it is listed here.

- **What flows.** Only the columns a page query names, and the rows its filters
  select, up to 1,000 a binding. A filter may use a column the page does not show, and
  the owner is told which. Formulas, lookups, rollups and link labels carry data from
  linked tables too, and the consent names those tables.
- **On whose authority.** The page owner's. Every viewer is served the same records,
  whatever their own access to the table. The data leaves the table only once the owner has
  confirmed it, after reading the queries in words and who can open the page now
  and later (the roles that open every page, the visibility, people and groups). The
  data is read again on every load and never stored in the page. Reads for members are
  not cached; reads for a public page are, as described below.
- **What is stored about it.** Per page version: who published it, a fingerprint of its
  queries, whether the owner consented, when and under which membership. Share requests keep
  the requester, the kind, an optional note, the decision and who made it. The audit trail
  records consent, withdrawal, auto-consent, `edit_data` grants, ownership changes and
  requests, with the text a person confirmed.
- **What is never logged.** Record values, filter values and the content address of a
  page served with its data. The audit entries and notifications name the page and the
  people, never a row.
- **What does not reach it.** A deleted member's consent lapses with their membership,
  and a page whose owner left serves no data until another owner confirms it.

### To people with no account { #table-data-on-a-public-page }

This is the one flow here that **leaves the circle of people who have an account**. A
page's [public link and its embeds](artifacts.md#live-data-on-a-public-link) can write the
same records into the page for anyone who opens the address, and for every site that
embeds it, with no sign-in. Two decisions open it, and a deployment that does not want
the flow leaves the first one off.

- **Off by default, organization-wide.** `public_live_data` is a switch only an Owner or
  Admin changes, as themselves. Off, no page shows data on a link or in an embed, whatever
  its owner confirmed.
- **Then per page.** The page's owner, or an Owner or Admin for them, confirms it after a
  screen that names the tables and columns and says who can read them - anyone with the
  link, its password and expiry, each embedding site. The consent is bound to the page
  queries and to that audience. Adding a site, removing the password, turning the link
  off, archiving the page, a new owner and a withdrawn member consent clear it.
- **What is stored.** On the page: the fingerprint of the queries it was given to, who
  confirmed it, the owner's membership and when. The organization row holds the switch.
  The audit trail records `organization.public_live_data_changed`,
  `artifact.public_data_consented`, `artifact.public_data_withdrawn` and
  `artifact.public_data_voided` with table and column names, the embedding sites, whether a
  password is set, the reason - never a row, a value or a visitor.
- **The cache.** A binding's records are kept for 30 seconds in the memory of the API
  process, so a busy page does not read its table once per visitor. They are **never
  written to Redis**, the database or a file, the memory is bounded in bytes
  (`ARTIFACT_PUBLIC_DATA_CACHE_BYTES`) and gone when the process stops. Every access gate runs
  before the cache is read, so turning the switch off or rotating the link ends the flow
  at the next load; what a visitor already loaded stays in their browser.
- **What is never logged.** Record values, filter values, the link's key and the content
  address of a page loaded with its data are kept out of logs, traces and audit entries.
  No visitor is recorded: the link counts openings, not people. Only the rate-limit key holds the visitor's IP, in Redis, for minutes.
- **Nobody is told why.** A visitor whose load fails a gate sees the page without its
  data and no reason, so the page does not say what a table holds or why it is hidden.
- **What a site that embeds the page sees.** The embedding site frames the page; the page
  runs in an opaque origin with no network, so the site cannot read the records out of
  the frame, but whoever opens the site reads them.

Records shown to anyone with a link can be copied by anyone who sees them. Bind a public
page only to columns that are meant to be public.

A deployment that must keep a table's rows from some of its members should not bind
a page to it that those members can open; the confirmation names who they are.

## Controls, and where each is proved

Each row names the mechanism in code and the test or page that pins it, or
the issue that will. A row whose last column is an issue is a gap, stated as
one.

| Control | Mechanism | Proved by |
| --- | --- | --- |
| Tenant isolation | `organization_id` on every organization-owned table, resolved from `X-Organization-Id` to a membership on every request; child rows reached only through their parent's check | `tests/integration/test_conversation_tenant_isolation.py` and its siblings; [Permissions](permissions.md) |
| Access to a row | Three layers: deployment admin, organization role, per-resource grant through `resolve_access`. A control the caller may not use is not rendered | `tests/api/` refusal tests; [Permissions](permissions.md#how-the-layers-combine) |
| Reading another person's chat | Owner, an explicit share, or the deployment's app admin - never an organization role. A project's chat is read through the project alone: whoever may see the project, its starter included, and nobody once they may not. A chat holding a room's messages, such as a task made from one, is read only by those of its readers who are in that room, and has no public link. Conversations have their own check, `ConversationService._may_read`, rather than the grant formula | `admin_conversations.py` requires `is_app_admin`; `tests/integration/test_conversation_tenant_isolation.py` |
| Credentials at rest | Envelope encryption per organization, versioned master keys, rotation with a dry run | [Secrets](secrets.md#what-never-happens), four guarantees pinned by tests |
| Content at rest | **Not encrypted by the application.** Postgres data, `media_data` and the sandbox workspace root rely on disk or volume encryption you provide. Uploaded and chat files are the exception when `FILE_STORAGE_BACKEND=s3` and `FILE_STORAGE_S3_ENCRYPTION` is `sse-s3` (the default) or `sse-kms` under a key you hold: each write then asks the store to encrypt them. Its third mode, `none`, sends no encryption header and exists for an S3-compatible store with no KMS | Operator control. [Configuration](configuration.md#uploaded-files-at-rest); `agenticos cmd doctor` prints which backend a running deployment is on |
| In transit, inbound | HTTPS at your proxy; `Strict-Transport-Security` when `ENVIRONMENT=production`; session cookies `httpOnly`, and `secure` from the request scheme on sign-in and refresh. The password-change route sets `secure` only in a production build | [Deploy](deploy.md#choose-a-reverse-proxy); `frontend/src/app/api/auth/login/route.ts` |
| In transit, to the stores | `POSTGRES_SSLMODE` and `REDIS_SSL`; `agenticos cmd doctor` reports whether the connection it made was encrypted | [Encrypted connections](configuration.md#encrypted-connections-tls); `tests/integration/test_store_tls.py` |
| In transit, to providers | HTTPS to every catalogued endpoint. A custom `base_url` is refused without a host or with credentials in it, but **`http://` is accepted**, for an Ollama or a gateway on the deployment's own network; a plain-HTTP profile pointing off that network sends prompts and the key in clear. Item 4 of the checklist lists every such profile | `refused_field("base_url", ...)` in the model profile service; operator control for the scheme |
| Secrets in responses, logs, audit, exports | No endpoint returns a plaintext; `SecretStr` everywhere; specs reference secrets by id | [Secrets](secrets.md#what-never-happens) |
| Personal data in logs | `app/core/logging.py` redacts email addresses, JWTs, API keys, bearer tokens, Discord interaction tokens, signed Discord attachment and WhatsApp media URL queries, the media id in a WhatsApp Graph lookup path, `password=` pairs and the secret segment of an address - an artifact's link key or content token, a shared conversation's, a workflow form's, a webhook test's, a channel link's or an invitation's token, or a workflow run's resume token - and the value of a credential query parameter - the agent widget socket's `visitor` and `token`, a sign-in's `code`, `state` and `invitation_handle`, and the `token` of an emailed link - from every log record, API and worker alike, uvicorn's access log and WebSocket lines included. A failed database statement is logged with its SQL but not its values: every engine hides a statement's parameters, and the filter redacts the `DETAIL:` line Postgres adds and the value quoted in an error about a bad value. The whole `DETAIL:` line goes, so diagnostics in it that are not personal, such as a deadlock's process ids, are hidden too. The same segments and values are redacted in Logfire spans and the endpoint arguments they carry, before a span is copied or printed. A Discord call authenticated by an interaction token, which travels in its URL, is not traced. The bundled Traefik and Nginx configurations leave the path, the query string and `Referer` out of the proxy's access log | `tests/test_logging.py`, `tests/test_discord_adapter.py` (interaction tracing), `tests/test_logfire_redaction.py`; the worker installs it in `app/worker/__main__.py`, and each ingestion child in `app/worker/child.py` (#440); [Deploy](deploy.md#choose-a-reverse-proxy) |
| Personal data reaching the model | The `guardrails` capability redacts IBANs, card numbers, US social security numbers, phone numbers and email addresses from prompts, answers, tool results and tool arguments when configured | [Capabilities](reference/capabilities.md); its tests under `tests/` |
| Personal data in a failure column | `rag_documents.error_message` and friends record the stage and class, never the client's text | `app/services/rag/failures.py` (#423) |
| Accountability | Audit entries share the acting transaction and fail closed; impersonation names both people; bulk exports are recorded | [Governance](governance.md#audit) |
| Audit export | `GET /audit/export`, CSV or JSONL over a window, gated on `audit:read` and recorded in the trail itself | [Governance](governance.md#audit) (#1422) |
| Tamper evidence on the trail | Every entry joins a per-organization hash chain, and each chain carries a checkpoint at its high-water mark, so a rewritten entry, a dropped tail and a deleted chain are all detectable. `agenticos cmd audit-verify` walks them and exits non-zero on a break | [Governance](governance.md#audit) (#1622, #1648). Detection, not prevention: whoever holds the database's own credentials can re-forge a chain or drop the checkpoint's trigger |
| Traces | `observability.content` per agent: `full` records everything, `none` records timing, tokens, cost and tool names only, and a specialist of that agent inherits it | [Environments](environments.md) (#1413); a `redacted` middle ground was decided against, [#1616](https://github.com/vstorm-co/agenticos/issues/1616) |
| Retention on a schedule | Per organization and per class - conversations with their files and the media offloaded from their history, runs and manifests, workspaces, agent memory, uploaded documents and audit - within a deployment-wide default, ceiling and audit floor. A daily sweep hard-deletes and records counts, never content. Virtual Tables' receipts, dispatched outbox rows and history are swept in the same run, on deployment-wide periods rather than per-organization ones. Backups and anything already shipped to an external collector are outside it. `notifications` is not one of those classes: it sweeps on its own fixed schedule instead, a _read_ row after 90 days and any row after a year regardless - `announcements` themselves are excluded, so what was sent stays answerable from the audit trail after its deliveries age out Generated media is also separate, under `GENERATED_MEDIA_RETENTION_DAYS`. | [Retention](governance.md#retention); `test_retention.py`, `tests/integration/test_retention_sweep.py`; the notification sweep is `tests/integration/test_notification_retention.py` (#1598, Decision 8); `test_generated_media.py`, `tests/integration/test_generated_media.py` |
| Erasure of one person | Account deletion reconciles what would block it, unlinks the attachment bytes after the commit, and purges what no cascade reaches - the notes agents wrote about them, their platform identities, their user-scoped workspaces. Memory erasure is also a call of its own | [What deletion reaches](#what-deletion-reaches) for what is deliberately retained; `test_personal_data.py` |
| Access to one's own data | A person reads what every agent here has written down about them at Settings → Memory, and may suppress a note, restore it or delete it. Reading somebody _else's_ store is the deployment administrator's alone - not an organization role - and is audited with the actor, the tenant, the subject and a reason, never the content | [Reading it, and erasing it](reference/capabilities.md#reading-it-and-erasing-it); `test_memory_self_service.py`. Everything else held about them comes back from `GET /me/data/export`, bounded and audited (#1421) |
| Enterprise identity | Google sign-in, passwords, generic OIDC against the provider you already run - configured by discovery from `OIDC_ISSUER` alone - and your own directory over LDAP or Kerberos. The directory's address, display name and stable identifier are kept on the account; its groups are read at each sign-in and not stored, only the memberships the organizations' mappings make of them. No SAML or SCIM | [Directory sign-in and groups](directory.md); `OIDC_ISSUER`, `LDAP_URL` |
| The controls matrix a security review reads | [Security](security.md#controls-matrix) maps each control to its mechanism and the test holding it, framed against HIPAA §164.312 and SOC 2 CC6–CC8; this page and [Rolling it out](rollout.md#what-your-security-review-will-ask) are the rest | [Security](security.md) (#1412) |
| Public surfaces | A hosted page's visitor key is random, never derived from the person; admission and uploads are rate-limited per address, the address held in a Redis key for the window and nowhere else | [Channels](channels.md#a-hosted-page) |
| Legal notices | The deployment's own Terms and Privacy URLs replace the built-in pages | [The deployment](deployment.md#identity) |

### Traces

Agent spans carry the agent name. In full traces, `user.id` identifies the member behind a run by UUID, including on delegated calls. Anonymous runs, runs acting as the agent and runs with `content: none` omit that attribute. AgenticOS ignores incoming trace context and keeps baggage out of outgoing HTTP headers.

`instrument_pydantic_ai()` runs with the library's default, so a span holds the
user's message, the model's answer and every tool argument and result. With
`LOGFIRE_TOKEN` unset, no `observability` token on any spec and no
`logfire_token_secret_id` on any environment, nothing is sent and the trace id
is still recorded locally. A deployment that needs traces without the content sets the agent's
`observability.content` to `none`, which records timing, tokens, cost and tool
names and no message text, and which a specialist of that agent inherits, whether
its author wrote it inline or the run's model invented it.

There is no third mode between the two. An export scrubbed by a PII filter is a
guarantee nobody can audit - one identifier the filter misses has left, and the
operator believes it did not - so the choice is deliberately the whole content or
none of it ([#1616](https://github.com/vstorm-co/agenticos/issues/1616)).

### What deletion reaches

Deleting is what the product does today when somebody asks; scheduled
retention is [#1420](https://github.com/vstorm-co/agenticos/issues/1420).

| Action | Removes | Leaves |
| --- | --- | --- |
| `DELETE /conversations/{id}` (the owner) | The conversation, its messages, tool calls, ratings, shares, `chat_files` rows and the knowledge searches made in it, by cascade - a voice call's transcript among them, since its turns are messages; the attachments' bytes under `MEDIA_DIR`, collected before the delete and unlinked after it commits; the thread's offloaded media objects by prefix; a container workspace through `purge_for_conversation`; the generated dataset drafts taken from it that still wait for a decision. Generated images, speech and video in these conversations are deleted with their rows; a job queued in the same transaction removes their files. | Run rows and manifests that named the conversation keep their prompt copy; a `voice_calls` row keeps its times and cost with the conversation link cleared. Dataset cases copied from it keep their text, with every link back to the conversation, its run and its messages cleared - the text may still hold personal data somebody wrote, and goes when that person is erased. Eval results already produced from those cases keep the answers and calls they recorded. Forks made from it keep their copied messages and tool calls, with the link to it cleared, and generated images in them stop loading; a fork's retention period runs from when it was made |
| `DELETE /projects/{id}` (`projects:edit`) | The project's container and every file in it; the chats whose starter's account is gone, which only the project still reached, with what deleting a conversation removes; the generated dataset drafts taken from those chats that still wait for a decision | Its other chats, kept as ordinary chats outside any project. Dataset cases copied from a chat it removed keep their text, with every link back to the chat, its run and its messages cleared |
| `DELETE /memory/person/{user_id}` (the person, or `members:manage`) | Every `agent_memory_files` row keyed to the person across the organization's agents, every recorded claim in the person's scope, and the copies shared out of those claims; the conversation text, facts, notes and requests in the manifests of the memory-maintenance and daily-briefing runs made for the person. A run that began before the erasure, one waiting for an approval included, or while it was still committing, writes nothing more to the person's memory, and a later daily briefing reads only the requests made after it. Commit-order protection also works without access to PostgreSQL control data. After a database restart or restore, start a new run before writing memory; older snapshots cannot authorize writes. Runs predating snapshot recording are blocked after any relevant erasure. It also removes the first messages and the proposals the daily briefings wrote for the person in the organization; a watch's findings stay | Notes keyed to a group chat the person spoke in |
| `DELETE /users/me` (your account after recent sign-in)<br>`DELETE /users/{id}` (administrator) | The account, its sessions, its personal organization and personal collections with their vector tables and files, by explicit teardown; conversations outside any project and chat files by cascade; their bytes, unlinked after the commit; and what no cascade reaches - the notes and claims agents recorded about them (`owner_key` is a string, not a foreign key) and the conversation text, facts, notes and requests in the manifests of the memory-maintenance and daily-briefing runs made for them, their platform identities, their user-scoped workspaces, the knowledge searches of every run they started, a project chat's included, the copy of an answer an eval score kept from one of their runs, the generated dataset drafts taken from the questions they typed, their conversations or their runs that still wait for a decision; the text of the dataset cases whose question they asked, in every version, found even after the conversation is gone, with the answers and calls eval runs recorded for those cases, the messages in the manifests of the agent's and the judge's runs that answered them and the arguments of the calls those runs held back; their turns in the earlier history of other people's cases, with the agent's answers to them; their comments kept as a case's note; the authoring assistant's quotes of them; and the drafts of the knowledge-gap topics holding their searches Generated images, speech and video in these conversations are deleted with their rows; a job queued in the same transaction removes their files. | Audit entries naming the actor id and, for some actions, the email - retained deliberately, because an entry with its actor removed is worse than one naming a deleted account. The identity provider's username the account held, in `oidc_usernames` with no account, so that it never links somebody else's Matrix account. Messages in conversations somebody else owns or in rooms, and the project chats they started, kept for the team with no starter; their turns there are drawn as a former member's. Dataset cases copied from their conversations or runs, kept with an "anonymised after erasure" mark and every link back to them cleared, so their curator can rewrite or remove them; an eval run leaves them out until then. A case written before cases recorded who asked, whose conversation was deleted before that, keeps its text. A case from somebody else's run that they only rated keeps its question and answer Generated media with no conversation are not linked to the person and expire after seven days. |
| Deleting a document or a collection | The rows, the vector table (or only the collection's chunks, while another collection or chunks no collection owns keep the table) and the stored file, through a durable flow after commit; the parse copy under `_rag_tmp`, when the document is deleted or its ingest job next runs, and otherwise by the hourly sweep once the copy is an hour old - within about two hours of the upload. A copy is kept while its document is still processing | Nothing, once the flow has run, except legacy chunks with no collection recorded on them, which can stay until the table is dropped while another collection or an operator's content keeps it; `sync_logs` counts remain |
| Deleting an organization | Everything scoped to it, with the same deferred teardown - its generated media by prefix, including files written before they were recorded | Personal collections that merely carried the id |

A room cannot be deleted; its owner archives it. Its messages, read markers and what agents remember of it (memory keyed `room:web:<room id>`) stay, archived or not, until the organization's [retention](governance.md#retention) removes them for age, as it removes other conversations and agent memory, or the organization is deleted.

Deleting an account takes the person out of every room first: a room they owned goes to whoever joined it first after them, or is archived when nobody is left. What they wrote in a room stays, drawn as a former member's.

Channel messages store only the sender’s text. Author labels are resolved from channel identities immediately before model dispatch, outside system instructions. The console and copy, pin and shortcut actions receive the plain body. Persisted histories and paused runs keep opaque identity references, and manifests omit the injected channel reference parts. Deleting an account removes its channel identities, so future requests cannot resolve that person’s platform labels; shared message bodies remain.

Account deletion keeps shared organization records. Private Vault credentials
the person leaves in a shared organization become available under that
organization’s Vault permissions. To keep a credential private, remove it from
the Vault before deleting the account.

None of these reach a backup. A restore brings back what was erased, so the
backup expiry is part of the retention policy and is written down with it.

### WhatsApp customers { #whatsapp-customers }

A [public line](channels.md#whatsapp-public-line) answers people nobody has linked
to an account, so it holds personal data about people who are not members.

- **The phone number** (`whatsapp_customers.phone`) is written when an unlinked
  sender is admitted as a stranger and cleared when they link. Holders of
  `channels:manage` see it in full in the customer view and can search by it. The
  search sends the number in the request body, and a request trace redacts any body
  field named `phone`, so the number does not reach a trace.
- **There is no automatic retention.** A customer row stays until somebody forgets
  the customer or the bot, organization or run it belongs to is deleted.
- **Stranger files** are owned by the member who created the binding, and follow
  that member's account deletion.

**Forget this customer** (or `channel-forget-customer`) erases a customer across the
organization's WhatsApp bots. It cancels their parked runs, deletes pending
approval notifications, and redacts the arguments, context and note of every
approval on their runs. It deletes the runs' manifests, which account deletion
does not, and the hand-back jobs that are not running. Their sandboxes are removed
after the commit. The approvals are marked expired without an audit entry each; the
single audit entry for the erasure records counts only.

What it does not reach:

- **The audit chain** keeps the entries written when approvals were asked or decided.
- **Table rows an agent wrote** for the customer: a row has no link back to the
  customer, so none can be found.
- **A member's earlier runs** from a period when the chat account was linked.
- **A turn in flight** at the moment of erasure. It finishes or fails against the
  deleted conversation, and the customer's next message starts fresh.
- **A running delivery job**, which survives until the job retention sweep.
- **Redis**, where a deduplication key lives for 15 minutes.
- **Logfire and Meta**, which keep what they received for their own retention, and
  **backups**.

## What a deployment has to decide and obtain

The software cannot supply any of these. Each is evidence the review will
ask for, distinct from the technical capability that makes it possible.

- **A processing agreement with each configured sub-processor** - every
  provider a `model_profiles` or `organization_secrets` row names, the
  embedding provider, LlamaCloud if a collection uses it, the search vendor an
  agent's `method` names, Logfire, the SMTP relay and Google if
  sign-in is enabled.
- **A data location statement per provider**, matched to the `base_url` each
  profile actually uses. A provider with an EU endpoint is only in the EU if
  the profile says so.
- **A training exclusion per provider**: the account setting or contract term
  under which API data is not used for training. The platform's own position
  is one sentence - it trains nothing - and the rest is theirs.
- **A processing agreement with Vstorm**, only if Vstorm operates the
  deployment.
- **A retention schedule** for conversations, files, memory, documents, runs
  and audit, and the backup expiry beside it. Until
  [#1420](https://github.com/vstorm-co/agenticos/issues/1420) enforces one,
  retention is a manual deletion.
- **Disk or volume encryption** on the database host, the media volume and the
  sandbox host, since the application does not encrypt content itself - and an
  egress rule on the sandbox host if agents may run commands.
- **The legal pages** the deployment links to, and who answers an access or
  erasure request. The mechanisms are here - `GET /me/data/export` and account
  deletion - but who receives the request and within what deadline is the
  controller's to state.

## Verifying one deployment

Reproducible checks, from the host, against the running deployment. Each prints
facts the review can attach; none prints a credential or a person's data. From
a source checkout, run these commands from `backend/` with the deployment's
configuration:

```bash
# 1. Can it run, and are the store connections encrypted? `postgres` reports
#    the TLS state of the connection the doctor itself made.
uv run agenticos cmd doctor

# 2. Every sealed credential still opens under the configured master keys.
uv run agenticos cmd vault-rotate --dry-run

# 3. The audit trail's hash chains and their checkpoints, recomputed. Exits
#    non-zero if any chain has been altered.
uv run agenticos cmd audit-verify

# 4. Everything this deployment actually configured: the settings that decide
#    what leaves, every provider and endpoint an agent can reach, the
#    credentials held by purpose, the collections and who embeds them, the
#    servers on your own network, the MCP servers, trigger portals, sync sources
#    and channel bots, the capabilities that reach an address of their own,
#    where runs are traced and how much content a span carries, how much of each
#    store a retention period would reach, and the files under `MEDIA_DIR` no row
#    points at any more.
uv run agenticos cmd data-protection-report --older-than 365
```

For a Compose deployment, use the installed CLI directly; the runtime image
does not include `uv`. Run from the deployment directory with the same Compose
files, environment file and project options as the running stack:

```bash
docker compose exec app agenticos cmd doctor
docker compose exec app agenticos cmd vault-rotate --dry-run
docker compose exec app agenticos cmd audit-verify
docker compose exec app agenticos cmd data-protection-report --older-than 365
```

Item 4 is the one to attach. It prints configuration and counts and never
content: no message text, no document, no secret value and no hint of one, and
a setting holding a credential is reported as set or unset rather than printed.

`--older-than` is the retention period under consideration, in days, and the
last column of its retention table counts the rows created before it. The daily
`apply-retention` job already sweeps each organization by its own
[retention](governance.md#retention) periods, measuring some classes from their
last activity rather than their creation, and no sweep reaches `embed_visitors`
or `app_admin_audit_logs`. So a row counted there is not necessarily one a
period would remove; the table's note says which stores the sweep reaches.

Its last section counts the bytes no row names any more. Deleting a conversation
or an account now unlinks their attachments after the commit, so that path no
longer adds to it; what it still finds is what predates those deletes, plus an
unlink a best-effort sweep did not complete.

The parse scratch directory is
excluded, having no row by design; the hourly `sweep-rag-scratch` job removes a
copy whose document is gone or no longer processing.

Generated media is counted since
`generated_media` records each file, so what shows up under a `generated_<org>`
directory is mostly a file generated before that table existed, which goes only
with its organization. It can also be a file whose unlink failed after its row
was deleted, or one still being saved, before its row is written. Everything else counted there is bytes the product
can no longer find and cannot delete. It reports a directory and a count rather than a
filename, because a stored path keeps the name the file was uploaded under.

Two sections are read off what runs rather than off a table. **Capability
destinations** lists the capabilities an agent is bound to that reach an address
of their own - `web_research` searches through DuckDuckGo with no credential and
therefore no row anywhere else in the report - and **Tracing** is read off each
runnable version: the default one, and the one each named
[environment](environments.md) pins, because a run through that environment uses
that version's observability rather than the default's.

What no command can produce is the other half of this page: the agreements,
locations and training exclusions of the previous section. Attach those beside
the output.

## Open conditions for a first rollout

Stated for the deployment this page was written against, and true of any
deployment until each closes.

**In the code, and standing:**

- Traces carry full content unless an agent sets `observability.content` to
  `none`. There is no filtered middle ground and there will not be one: a
  partly-scrubbed export is a guarantee nobody can audit
  ([#1616](https://github.com/vstorm-co/agenticos/issues/1616)).
- **Content at rest is the operator's.** Message bodies, documents and their
  vectors, and sandbox workspaces are plaintext columns and files; the vault
  seals credentials, not content. Uploaded files can go to an S3-compatible
  store that encrypts them server-side, but the database and the media volume
  are protected by disk or volume encryption or not at all.
- **A room cannot be deleted.** Archiving hides it but erases nothing: its
  messages and what agents remember of it stay until the organization's
  retention period removes them or the organization is deleted
  ([#3902](https://github.com/vstorm-co/agenticos/issues/3902)).

**Closed, and answered above rather than here:** the audit trail's tamper
evidence (#1622, #1648), the per-agent trace content mode and its inheritance by
specialists (#1413, #1699), tracing in the process that runs a fired agent
(#1700), the HIPAA and SOC 2 controls matrix in [Security](security.md#controls-matrix)
(#1412), erasure and export of one person's data (#1421), the S3 backend with
server-side encryption (#1423), and generic OIDC sign-in (#1419).
Traces have no filtered middle ground and will not get one
([#1616](https://github.com/vstorm-co/agenticos/issues/1616)); `none` is the
answer for a deployment that may not export content.

**In the deployment, decided by its operator:** the agreements, locations,
training exclusions, retention schedule, backup expiry, disk encryption, sandbox
egress and legal pages of the previous section. Each is the kind of evidence
`data-protection-report` deliberately cannot produce.

A review that finds every row above either closed or accepted in writing has
what this page can give it. The rest is the deployment's.

## Deployment diagnostics { #deployment-diagnostics }

The collector receives installation health, coarse usage buckets, grouped failure
counts (a component, a closed error code and a count, never exception text) and
pseudonymous foreground presence, which each signed-in browser or app sends to it
directly. Reporting is enabled by default, including upgrades with
older `.env` files, and the default collector is a remote address,
`https://analytics-agenticos.testapp.ovh`. See [diagnostic configuration](configuration.md#diagnostics)
for the exact fields, retention, how to point it at your own collector, and how to
turn it off with `DIAGNOSTICS_ENABLED=false`.

## iMessage bridge data { #imessage-bridge-data }

The optional iMessage channel sends message text and explicitly attached files through the organization's configured BlueBubbles Mac and Apple Messages. The Mac and its Apple account are additional places where copies can remain. AgenticOS stores linked addresses, channel conversations, runs and uploads under the existing channel retention and erasure rules; deleting them here does not delete copies on the Mac or in Messages. Private notifications require an explicit route; group conversations never inherit private profile memory.

The server password and a separate callback credential are vault-sealed. The HTTP client keeps its password out of client-visible request URLs; the bridge itself still receives its required query credential, so its operator must protect its own logs and network.

## Copilot OAuth { #copilot-oauth-storage }

Personal Copilot OAuth access tokens use the existing user-sealed model credential store; no organization-key fallback occurs. Device authorization state is owner/tenant/agent-bound and expires in Redis; tokens never reach API responses or audit details. New sign-ins, key replacement and disconnection advance a database generation in the same transaction. This metadata survives key deletion to refuse older pending grants, is included in the owner’s personal-data export without the generation value, and is removed with membership or user deletion. Disconnect removes the local credential; revoke the OAuth application separately in GitHub.
