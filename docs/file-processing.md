# File processing

This document covers how files are handled in two contexts: chat file uploads,
which belong to the person who made them, and RAG document ingestion, which
belongs to a collection and is gated on
[who may reach it](#who-may-reach-a-collection).

## Chat file uploads

When a user uploads a file in the chat interface, the following pipeline runs:

### Flow

```mermaid
flowchart TD
    U["Upload<br/><code>POST /api/v1/files/upload</code>"] --> V["Validate<br/>MIME against the allowed list, size limit"]
    V --> C["Classify<br/>image · pdf · docx · spreadsheet · document · presentation · email · text"]
    C --> P["Parse<br/>extract text — images skip this"]
    P --> S["Store<br/><code>media/{user_id}/</code>"]
    S --> R["Record<br/>a <code>ChatFile</code> row"]
    R --> L["Link<br/>attached to the message by <code>message_id</code>"]
    L --> D["Display<br/>a card per attachment: name, excerpt, type, size"]
```

The upload response carries a `preview` — the first three lines of the extracted
text, bounded at 240 characters — so the card can show what is *in* the file
rather than only what it is called. The browser cannot derive it: a PDF is bytes
until this service has parsed it, and the client holds an id and a filename once
the upload has answered. It is `null` for an image and for a file no parser could
read, and a card with no excerpt shows its thumbnail or its name alone.

### The blocking work runs off the request loop, on its own pool

Parsing an upload — PyMuPDF over every page, openpyxl over every cell, a decode of
the whole file — and reading or writing its bytes are blocking with no suspension
point. So they run on a thread rather than the request loop; one large upload would
otherwise freeze every other request and agent stream on the worker.

They run on a **dedicated, bounded** pool (`app/core/blocking.py`, sized by
`FILE_IO_MAX_WORKERS`), not `asyncio`'s shared default executor. That executor also
carries `bcrypt` password hashing and pinned-host DNS, and a burst of uploads must
not occupy every worker there and leave sign-in and outbound requests queued behind
an unbounded backlog of upload buffers
([#1108](https://github.com/vstorm-co/agenticos/issues/1108)).

The write is also **cancellation-safe**. An executor cannot interrupt a running
`write_bytes`, so a cancelled upload waits the write out and deletes the file it
created — the caller never receives a storage path, so it could otherwise neither
record nor clean up the orphan.

### The whole page is the drop target

A file dragged over the chat is accepted **anywhere on it**, not onto the
composer. The composer was the only target, which made attaching something a game
of hitting a strip a few centimetres tall — and missing it was not a no-op: the
browser's default for a dropped file is to *open* it, so the tab navigated away
from the conversation and whatever was half-typed in it. The same
`preventDefault` that lets the page take the file is what stops the browser taking
it, so listening on the window fixes both halves at once.

While a file is over the page, an overlay covers it: the ground blurred, a dashed
card in the middle, and the per-file size limit written on it — a 60MB video
refused *after* the drag is a round trip nobody needed to make. It is portalled to
the body rather than positioned from the composer, because `fixed` is measured
against the nearest transformed ancestor and one `backdrop-blur` on a wrapper
above would quietly shrink the overlay to a corner.

Two things it deliberately does not do. A drag carrying anything **other** than
files — selected text, a link, one of the app's own draggable rows — is left
entirely alone, not even prevented. And nothing is accepted while the composer is
disabled: an archived conversation, a run waiting on an approval. The overlay not
appearing is what says so.

### A long paste is a file

Pasting more than **2000 characters** into the composer uploads the text as
`pasted-<date>.txt` instead of inserting it. The textarea is left untouched, so
the question gets typed beside the thing it is about, and the transcript holds an
attachment rather than one enormous bubble. Sent with nothing typed beside it,
the paste is the request: the agent is told to do what the pasted text asks,
rather than to analyse an attached file.

The threshold is the whole of the design. Somebody who pastes a paragraph and
presses enter meant that to *be* the message, so it sits above anything a person
would paste as a question — roughly 350 words — and below any document. Under it
nothing changed: the text lands in the textarea as it always has.

After that it is an ordinary `text/plain` attachment and everything below applies
to it unchanged, which is the point: an agent with a workspace gets the paste as
a file it can open, and one without gets the text in its prompt.

### Supported file types

| Category | MIME Types | Extensions | Processing |
|----------|-----------|------------|------------|
| **Images** | image/jpeg, image/png, image/webp, image/gif | .jpg, .png, .webp, .gif | Stored as-is. Sent to LLM as `BinaryContent` for vision analysis. |
| **TIFF** | image/tiff | .tiff, .tif | Stored as-is; converted to PNG page(s) at the point it is shown to the model, capped at `CHAT_TIFF_MAX_INLINE_PAGES`. Not shown inline in the browser — served as a download. |
| **PDF** | application/pdf | .pdf | Text extracted via configured PDF parser. Appended to prompt as context. |
| **DOCX** | …wordprocessingml.document | .docx | Paragraphs extracted via `python-docx`. Appended to prompt as context. |
| **DOC** | application/msword | .doc | Converted to text through a managed LibreOffice (`soffice`) subprocess. Needs LibreOffice in the image; absent, the text is reported as unavailable. |
| **Spreadsheet** | …spreadsheetml.sheet, …ms-excel.sheet.macroEnabled.12, application/vnd.ms-excel, …opendocument.spreadsheet | .xlsx, .xlsm, .xls, .ods | Every sheet read, named, rows tab-separated — `openpyxl` for OOXML, `xlrd` for legacy `.xls`, `odfpy` for `.ods`. Appended to prompt as context. |
| **Presentation** | …presentationml.presentation, …opendocument.presentation | .pptx, .odp | Shape text, table cells and slide notes via `python-pptx` (`.pptx`) or `odfpy` (`.odp`). Appended to prompt as context. |
| **Document (OpenDocument)** | …opendocument.text | .odt | Paragraphs via `odfpy`. Appended to prompt as context. |
| **Email** | application/vnd.ms-outlook | .msg | Headers and body read from the OLE/MAPI streams via `olefile` (BSD); embedded attachments listed by name, not recursed. Appended to prompt as context. |
| **Text** | text/plain, text/markdown, text/csv, text/html, text/xml, application/xml, application/json | .txt, .md, .csv, .html, .xml, .json | UTF-8 decoded directly (XML by its declared BOM/encoding). Appended to prompt as context. |
| **Archive** | application/zip, application/x-zip-compressed, application/gzip, application/x-gzip | .zip, .tar.gz, .tgz | Read whole at upload and refused if unsafe (see [Archives](#archives)). Its text is the list of what it holds. Unpacked into the workspace; refused by an agent without one. |
| **Code and logs** | any declared type; classified by extension | .log, .jsonl, .ndjson, .tsv, .ini, .cfg, .conf, .properties, .c, .h, .cpp, .hpp, .cs, .go, .rs, .java, .kt, .swift, .rb, .php, .lua, .r, .scala, .dart, .sql, .sh, .bash, .zsh, .ps1, .bat, .tf, .hcl, .proto, .graphql, .vue, .svelte, .tex, .bib, .rst, .adoc, .srt, .vtt, .diff, .patch, .lock and others | UTF-8 decoded as text, like the row above. |
| **Operator-listed** | stored as `application/octet-stream` | whatever `CHAT_EXTRA_UPLOAD_EXTENSIONS` names | Stored with no text (file type `binary`). Written to the workspace; an agent without one is told it cannot open it. |

### Where an attachment goes depends on the agent

The "appended to prompt" column above is what happens to an agent with **no
workspace**, and it is the whole file, on every turn. A two-hundred page report
costs its full token weight when the user asks the first question and again when
they ask "and what about March"; a fifty-megabyte CSV cannot be attached at all.

An agent with the [`sandbox` capability](reference/capabilities.md#files-shell)
gets the file instead of the text:

| Attachment | No workspace | With a workspace |
|---|---|---|
| text, csv, md, json, xml | parsed text pasted inline | written to `uploads/`, message carries a reference and a 20-line head |
| pdf, docx, spreadsheet, document, presentation, email | parsed text pasted inline | written to `uploads/`, with the extracted text beside it unless the runtime can read it (`email` always gets it — `lit` cannot read `.msg`); reference and a 20-line head |
| image | `BinaryContent` | `BinaryContent` **and** written; reference names the path |
| tiff | PNG page(s) as `BinaryContent`, page cap noted | original `.tiff` written; PNG page(s) shown, page cap noted |
| archive (`.zip`, `.tar.gz`) | refused: the model is told the agent has no workspace to unpack it into, and nothing of it is pasted | unpacked into `uploads/<id>-<name>/`; reference names the folder and lists the top of the tree |

If the workspace is unavailable when an image is attached, the model still receives the image directly within the per-image and per-turn byte limits. The prompt explains that the workspace is unavailable.

### Archives { #archives }

A `.zip` or `.tar.gz` is how a repository, or any folder of files, is given to an
agent. The platform unpacks it on the server, before the agent runs, rather than
giving the archive to the agent to unpack. A stored workspace has no shell to run
`unzip` in, a sandbox image is not certain to have one, and an archive is a known
way to write outside a folder. One check on the server can be tested; an agent
running `tar -xf` on what it was given cannot.

The archive is read whole when it is uploaded. The upload is refused with a 400,
and nothing is stored, when:

- a member's path leads outside the archive (`../`), starts at the root (`/etc/x`)
  or at a drive (`C:/`), contains a backslash or a control character;
- a member is a symlink, a hard link, a device file or a FIFO;
- the same path is in it twice, or as both a file and a folder;
- a member is encrypted, or the file is not the archive its name says;
- it holds more than `WORKSPACE_ARCHIVE_MAX_ENTRIES` files and folders (5000),
  unpacks to more than `WORKSPACE_ARCHIVE_MAX_BYTES` (200 MiB), or unpacks to more
  than `WORKSPACE_ARCHIVE_MAX_RATIO` times its own size (100) — a decompression
  bomb. Sizes are measured while the members are read, not taken from the
  archive's headers, which can be false;
- one file in it unpacks to more than `WORKSPACE_ARCHIVE_MAX_MEMBER_BYTES`
  (100 MiB), since an unpack holds one file in memory at a time.

The upload limit, `CHAT_MAX_UPLOAD_SIZE_MB`, applies to the archive itself.

For an agent with a workspace, the members are written under
`uploads/<first 8 hex of the file id>-<archive name without .zip>/`, with their
folders kept — `repo.zip` holding `repo/src/app.py` becomes
`uploads/3f2a1b9c-repo/repo/src/app.py`. The reference names that folder and
starts with the first lines of the list of members. The members are written one
at a time, so only one member is in memory at once. If the workspace refuses a
write part of the way through, or the turn is stopped during the unpack, the
folder is removed: the model is told the archive could not be written, and a
half-unpacked tree is never taken for a whole one.

An agent without a workspace has nowhere to unpack it. The model is told that it
cannot open the archive and is not given the list of members, because a list of
paths would let it answer questions about code it cannot read.

To get files out again, the chat's **Files** panel offers each folder, and the
whole workspace, as a `.zip` — see
[Sandbox: downloading a folder](sandbox.md#downloading-a-folder-as-a-zip).

**A later turn still has the file.** What the attachment added to the prompt -
the paste, or the reference and its head - is kept beside the message and
replayed with the history, so "and what about March" reaches a model that still
knows the file is there. A picture is named in that history rather than sent
again; an agent that needs to look at it once more asks for it, or opens it from
`uploads/` when it has a workspace.

**A file whose turn stopped is put back by the next one.** A file is tied to the
message it came with before the run starts, so it cannot be attached again. If the
run answering that message ended without completing — failed, cancelled, or stopped
by a budget or the loop guard — the same agent's next turn for that person in that
conversation writes the file back to `uploads/` (with its extracted text, where the
workspace cannot read the original, and that text alone if only it is missing)
before it first uses the workspace: at once for a stored workspace, on first use for
a sandbox. The run is told to list `uploads/` before it says a file is missing, and
to say a file could not be put back if it is still not there.

Only the person's own files are put back, only from that agent's interrupted turns,
the newest 50 at most, and only until that agent completes a turn for the same
person that started after the interrupted one ended and actually reached attachment setup in its workspace.
A completed turn without a workspace, or without using its sandbox, leaves this window open. A turn run with an API key, for
a widget visitor or released from an approval by somebody else does not end that
period. A file removed after that stays removed.

Some files are not put back: those of a turn a guardrail blocked, since the input
guardrail refused what that turn carried; those of a prompt whose run was never
opened, which belongs to no agent; files on a turn run with an API key or for a
widget visitor.

When the agent has an input guardrail, each file is also screened before it is put
back, over what the guardrail would read of it: its name, its path and its first
lines. A turn can stop before the guardrail reads its input, for example on a
budget, so a file the guardrail refuses is not written, and the log names its id
only. When every file is refused, the run is not told that any may be back.
Without an input guardrail, nothing changes.

**The extracted text comes with it only where nothing can read the original.** A
`.txt` of the parse used to be written next to every PDF, `.docx` and spreadsheet,
on the reasoning that a shell has no library for any of them — `read_file` on an
`.xlsx` returns mojibake, and `run_python` has no filesystem at all. On a runtime
carrying `lit` that reasoning is stale: `lit parse q3.xlsx -o q3.md` is one
command, with OCR for a scan and LibreOffice for the legacy formats
(`sandbox.md`), so the sibling is a second copy of the file's contents on disk to
save a tool call.

By default it is written everywhere else. Automatic suppression depends on the runtime: a
`state` workspace is files with no shell at all, a Daytona sandbox and a
deployment's own runtime carry whatever their image carries, and none of them have
`lit`. The condition is whether this deployment *described* the runtime to the
model — the same briefing the run appends to its instructions. Told it has `lit`,
no sibling; anything else, the text goes beside the file.

In the agent builder, open **Toolbox → Sandbox → Settings**. With **Container** or
**Computer** selected, enable **Skip extracted text files for documents** below
**Shell commands** if the agent can read originals with its own tools. In YAML,
set `skip_document_text_companions: true`. Then publish the agent.

This skips new text companions when staging or restoring PDF, Word, spreadsheet and
presentation attachments, including Project chats that process originals under
`PROJECT_DIR`. Existing files are left in place. Email keeps its extracted text.

Parsing still happens server-side either way, because the *text* is what an agent
with no workspace gets and what the 20-line head in the message comes from.
Accepting the upload without parsing would reach an agent with a workspace as
unreadable bytes and an agent without one as nothing at all.

**Limitations.** A scanned PDF or TIFF yields an image, not OCR text — the chat
path has no OCR (the knowledge base does, through LiteParse). Office and DOCX tables
are flattened to tab-separated or newline text. DOC needs LibreOffice in the image;
without it the text is reported as unavailable. A `.msg`'s embedded attachments are
listed by name, not extracted. A multi-page TIFF shows up to
`CHAT_TIFF_MAX_INLINE_PAGES` pages to the model; an agent with a workspace opens the
rest from the original on disk. Extracted text is capped at
`CHAT_PARSED_TEXT_MAX_CHARS`, and per-file and per-turn prompt budgets bound what a
no-workspace agent is pasted.

**The cap is a budget the readers spend, not a cut after the parse.** A PDF is
loaded a page at a time and stops at the page that crosses the cap, or after 2,000
pages. An `.xlsx` streams its rows, stops at the row and reads at most a million
cells, so a sheet that declares a huge empty range costs nothing extra, and one
stopped by that count ends with a note saying so. DOCX, PPTX,
ODT and ODP stop extracting text at the paragraph or slide, but their libraries
decompress and parse the whole file first, within the archive size limits. Plain
text, `.msg` and `.doc` are read whole. Text that goes past the cap ends with a marker
saying the rest of the document is left out.

**A refused write is said once, about the workspace.** A run whose workspace will
not take a file is a run whose shell and file tools will fail too, and a per-file
line cannot say that: a turn read each failure as a problem with the command it
had just written and kept trying — `ls`, then a `curl` of a `data:` URI, then
three workarounds offered to the person, across two turns. One sentence now says
the workspace is unavailable and that another attempt will fail the same way.

**A turn the input guardrail blocks writes nothing.** The reference and its head
are screened by the agent's input edge before the file is written, so a file in a
blocked turn never reaches `uploads/` and a later turn cannot open it. See
[Guardrails](reference/capabilities.md#guardrails).

The reference is what the model actually reads:

```
Attached file: raport.csv (/uploads/3f2a1b9c-raport.csv, 2.4 MB, text)
First 20 lines:
month,total
jan,10
...
```

Enough to tell a sales export from a log and to see the column names — which is
what the model needs in order to decide whether reading the rest is worth a tool
call. The file has stopped being context and become data.

Four things about it are deliberate:

- **Images go both ways.** The model must still *see* the picture — that is what
  a multimodal model is for, and a path string is not a substitute — and it must
  also be able to resize or crop it, which needs bytes on a filesystem. Above
  `SANDBOX_INLINE_IMAGE_MAX_BYTES` only the file is kept, because past that point
  paying for the bytes twice stops being worth it.
- **A PDF gets both halves.** The bytes are what a person asked to be given; the
  text this platform already extracted is the half a shell can actually read.
- **The same file is written once.** The path is derived from the `ChatFile` id,
  so re-attaching it on turn five resolves to the path it already has — an upload
  costs one write, not one per turn for the rest of the conversation.
- **The filename is not trusted.** `../../etc/passwd` becomes `etc_passwd`; two
  files called `report.csv` cannot overwrite each other.

A file that cannot be stored — a full workspace — falls back to the inline path
rather than vanishing, and one the file store cannot load is skipped rather than
failing the turn: the person asked a question, and answering without the
attachment beats not answering.

Routing happens in `app/services/attachments.py`, called from the chat runner
rather than from each surface. It has to be there: where a file goes depends on
whether the agent has a workspace, and that is decided by `prepare`, which has
not run when a surface is assembling its prompt.

### Who reads an attachment { #who-reads-an-attachment }

A PDF, Word file, spreadsheet, presentation, OpenDocument file or email attached
in a chat is turned into text by a **reader**. The organization chooses it under
its settings (*Reading chat attachments*, `attachment_reader` on
`PATCH /orgs/{id}`, which needs `org:settings` and is audited as
`organization.attachment_reader_changed`):

| Reader | What happens at upload |
|---|---|
| Built-in (`builtin`, the default) | The readers in the table above, during the upload: PyMuPDF for a PDF, `python-docx` for Word, and so on. |
| A parser connection (`connection`) | A *Document parser* service connection reads it in a background job: Docling Serve, a [vision model](#vision-model-options) or a [Markdown server](#markdown-http). The upload answers at once with `read_status: pending`. |
| None (`none`) | Nothing reads it. The file is stored and goes to an agent as a file. |

An agent may choose otherwise in its spec (`attachment_reader`, under **Build**
→ *Reading chat attachments*): a scan-heavy agent on a vision model, a coding
agent on none. Left out, the agent follows the organization. A connection named
there is checked when the agent is published, and refused there when the
organization cannot use it, rather than at the first upload. The console uploads
for the agent it addresses (`POST /files/upload?agent_id=`), so the file is read
the way that agent reads; an upload with no agent uses the organization's reader.

Newly naming a connection that carries a key needs `connections:view`, at publish
and when the draft is tested, as it does for a collection; the connection the
published version already reads with stays usable by anyone who edits the agent.
The organization's own reader follows the same rule: a keyed connection chosen
there needs `connections:view` too, unless it already is the organization's reader.

A channel stores a message's files before it knows which agent answers, so with a
connection as the organization's reader a channel file is stored unread and read
for the turn the way that turn's agent reads.

A connection only receives what it reads. A spreadsheet has no pages for a
vision model to draw, so it is read by the built-in reader; a format a Docling
Serve does not take likewise. A connection that has since been deleted, paused or
changed to another kind is not replaced silently: the read fails and names it.

**Waiting for the read.** The upload response and `GET /files/{id}/info` carry
`read_status`: `ready`, `pending` while the job runs, `failed` with a reason in
`read_error`, or `unread` for the reader *none*. An API key polls it with `agents:run`, the
scope the upload takes, and sees only its own uploads. The composer shows *Reading…* on
the file's chip and holds Send until every file has been read. A turn that
arrives while a file is still `pending` (from the API, a channel or a widget)
waits for it up to `CHAT_ATTACHMENT_READ_WAIT_SECONDS`, then goes on: the model is
told the text is still being read. When the read finishes later, the history of
the turns that follow carries its text with that message, or why it could not be
read, so the file need not be sent again. A failed read is said the same way, with the
reason, and a file nothing read is named as not read. A connection reads at most
`CHAT_ATTACHMENT_READ_MAX_PAGES` pages within
`CHAT_ATTACHMENT_READ_TIMEOUT_SECONDS`; an outage is retried once, a refusal of the
document is final.

**Agents that open originals.** An agent with a workspace whose runtime reads a
document itself gets the file and is never made to wait for the built-in reader.
Its preview is the short built-in one. A parser connection's text, when there is
one, is written beside the file as its text companion (the same rule as
[`skip_document_text_companions`](reference/spec.md)), because a vision model's
reading of a scan is better than what the runtime would get from the text layer.

If a later turn's agent reads differently from the one the file was uploaded for,
the file is read again for that turn with the new reader.

NUL characters are removed from the extracted text before it is stored so
PostgreSQL can accept the upload. The original bytes are kept. The built-in reader reads typeset ligatures as their letters (`ﬂoor` as `floor`),
as a knowledge base, a file read from a connected account and a workflow's document
step do.

The `CHAT_PDF_PARSER` variable that used to select between three parsers is
gone. Both alternatives were wrapped in `except Exception: return
self._parse_pdf_pymupdf(data)`, so a deployment setting it to `llamaparse` or
`liteparse` had been silently using PyMuPDF anyway — and the LiteParse branch
could not have worked at all, calling a `parse_async` method the binding does
not define.

### Size limits

An attached sandboxd container accepts files above 100 MiB in 8 MiB parts. Keep the tab open. The browser reports progress and the container publishes the file only after the final part. A file must fit within the remaining project or chat quota. Choose a new name if the destination exists.

If the access token expires during an upload, the console refreshes the session and resends only the rejected part once. Closing the tab or signing out interrupts the transfer.

In a project chat, confirm sharing before uploading to the project. In a standalone chat, start a conversation with its own sandboxd workspace first. The composer includes the path in the draft. Removing the path or deleting the file from the shell does not refund the chat quota. To process a large file, read it in the container. Ordinary attachments, knowledge base ingestion, previews and downloads have separate limits.

!!! warning "Two ceilings, and the browser has its own copy of one"

    A chat attachment is refused by `CHAT_MAX_UPLOAD_SIZE_MB` (100 MiB); a
    knowledge-base document by `MAX_UPLOAD_SIZE_MB` (100 MiB). The frontend
    container reads the same `CHAT_MAX_UPLOAD_SIZE_MB` at runtime, so give both
    containers one value: too high on the browser's side and the composer accepts
    a file the API refuses, too low and it refuses one the API would take.

- Maximum attachment size: `CHAT_MAX_UPLOAD_SIZE_MB` (default: **100 MiB**). This is
  the section's own limit — a chat attachment is refused by this number, not by the
  knowledge base's `MAX_UPLOAD_SIZE_MB`, and the two are separate settings
  because an attachment to an agent with no workspace is pasted whole into the prompt
  while a knowledge-base document is chunked and embedded.
- A knowledge-base document is capped by `MAX_UPLOAD_SIZE_MB` (default: **100 MiB**)
  instead.
- The whole request body is capped above both, at the larger of them plus a multipart
  allowance, so raising either ceiling raises that with it.
- The limit is enforced server-side after reading the file content. The browser's own
  check reads the same `CHAT_MAX_UPLOAD_SIZE_MB` from the frontend container's
  environment, so the two containers should be given one value: too high and the
  composer accepts a file the API refuses, too low and it refuses one the API would
  take.

### Storage

Every uploaded file — a chat attachment, an avatar, the deployment's mark, the
original of a knowledge-base document — goes through one storage backend, chosen
by `FILE_STORAGE_BACKEND` at deployment time and never per organization. Whatever
the backend, a row records the same **storage path**: `{owner}/{uuid}_{filename}`.

`local`, the default, writes them under `MEDIA_DIR`:

```
media/
  {user_id}/
    a1b2c3d4e5f6_document.pdf
    f6e5d4c3b2a1_screenshot.png
    ...
```

`s3` writes the same paths as object keys in an S3-compatible bucket, under
`FILE_STORAGE_S3_PREFIX`, and asks the store to encrypt every one of them —
SSE-S3 by default, SSE-KMS with a key the deployment names. See
[configuration](configuration.md#uploaded-files-at-rest) for the settings.

Knowledge-base ingestion with local storage still needs the API and worker to
share `MEDIA_DIR/_rag_tmp`. With S3, each worker execution downloads its own
stored object and removes the temporary copy on completion, parser failure or
cancellation. No API scratch volume is shared between pods; see
[Kubernetes deployment](kubernetes.md). A killed child can leave a temporary copy
until the pod is replaced.

!!! info "Which backend to run, and what each one asks of you"

    Local is the honest answer for a single host: encrypt the volume, and the
    files are as protected as the disk. It stops being one at the second API
    replica — two containers, two disks, and a file uploaded to one is a 404 on
    the other — and when a client wants their files under a key they control.

    Switching backend does not move what the other one already holds, and
    nothing here migrates it. It is a decision taken when the deployment is set
    up; a later switch needs the files copied across by hand, and the paths are
    the same on both sides so a copy is enough.

    Agent workspaces are not in either backend. A `state` workspace lives in this
    database and a `docker` one in the sandbox host's own storage, so an object
    store does not change where they are — see [the sandbox](sandbox.md).

`agenticos cmd doctor` prints which backend a running deployment uses and whether
encryption is on.

### Mail attachments in a workflow { #mail-attachments-in-a-workflow }

A [workflow](workflows.md#from-an-email) started by a Gmail or Outlook message
stores the message's attachments as files of that run, inside the run and never in
the poll that read the mailbox. They follow the chat-upload file type allowlist and
size limit: of the attachments a mailbox lists, only the first 10 per message are
considered, and 25 MiB per message. One left out is listed with the reason, and a
test run fetches nothing.

A `.zip` or `.tar.gz` is left out as `type_not_allowed`:
a chat checks an archive member by member before it unpacks it (see
[Archives](#archives)), and nothing checks one that a workflow receives.

An HTML file in a workflow, such as a stored page or an attachment, is read by
[`html.parse`](reference/workflow-nodes.md#html-parse), not by `text.extract`, which
reads documents and would return the markup as text.

### ChatFile model

The `ChatFile` database model tracks uploaded files:

| Field | Type | Description |
|-------|------|-------------|
| `id` | UUID | Primary key |
| `user_id` | UUID/FK | Owner (used for access control) |
| `filename` | String | Original filename |
| `mime_type` | String | Resolved (canonical) MIME type — an `application/octet-stream` `.tiff` is stored as `image/tiff`, so the download and inline-conversion paths read one trustworthy field. Rows uploaded before FA-013 keep their declared type; readers tolerate both. |
| `size` | Integer | File size in bytes |
| `storage_path` | String | Relative path in storage |
| `file_type` | String | Classified type: `image`, `pdf`, `docx`, `spreadsheet`, `document`, `presentation`, `email`, `text` |
| `parsed_content` | Text | Extracted text content (NULL for images) |
| `message_id` | UUID/FK | Linked message (set when message is sent) |
| `created_at` | DateTime | Upload timestamp |

### Ownership & access

- Only the file owner can download their files (`GET /files/{id}`).
- The `FileUploadService.get_user_file()` method compares `chat_file.user_id`
  against the requesting user's ID. Returns `NotFoundError` on mismatch.
- **Ownership is the whole rule, and nothing widens it.** No permission, no
  organization role and no grant reaches another person's chat file through this
  API — unlike a collection, which a grant can open up. The comparison is against
  `user_id` and there is no second branch to hold a wider case.
- **The link step takes the same rule.** A message attaches only the sender's
  own *unlinked* files: an id naming another user's file, or one already on a
  message, is refused rather than silently applied — so a turn can neither
  render a stranger's filename nor pull an attachment off the message it
  already hangs on.

## RAG document ingestion

In **Documents**, open **Name**, **Parsed with** or **Status** to filter or sort the whole knowledge base. Combine part of a name with a parser and a status. **Missing picture descriptions** finds completed files with images to retry. Select the same sort direction again to restore the newest files first.

In [Activity → Runs → RAG & summaries](console.md#activity), a batch of chunks sent to the embedding model appears as one request. A picture description or a page sent to a vision parser has its own row. A cached description makes no new model call. Activity shows usage when the provider reports it. The billing totals still come from the run and ingestion records.

When documents are ingested into the RAG knowledge base (via CLI or API), a
different pipeline handles parsing, chunking, and embedding.

### Ingestion flow

```mermaid
flowchart TD
    I["Input<br/>a path (CLI) or an upload (API)"] --> P["Parse<br/><code>DocumentProcessor</code> picks a parser by type"]
    P --> C["Chunk<br/>size, overlap and strategy are configurable"]
    C --> E["Embed<br/>through the collection's provider"]
    E --> S["Store<br/>vectors in <code>rag_&lt;collection&gt;</code>"]
    S --> T["Track<br/>a <code>RAGDocument</code> row carries the status"]
```

!!! note "Over the API the order is the other way round"

    The `RAGDocument` row is written **first** and the middle four steps run in a
    background task with a session of their own - which is why an upload answers
    `202 {"status": "processing"}` rather than waiting.

Concurrent first writes to the same collection wait for its table and indexes
to be created in one transaction. If creation fails, that transaction rolls
back and a waiting write can create the table.

There are two addresses an upload can arrive at —
`POST /rag/collections/{name}/ingest` and `POST /kb/{kb_id}/documents` — and both
answer **202** with the same `RAGIngestResponse`, every field of it,
`"document_id": null` included. The vector store's id for the document does not
exist until the worker has indexed it.

One of the two used to omit the key rather than send it null, so a client
normalising the answer got a different shape from each
([#560](https://github.com/vstorm-co/agenticos/issues/560)).

**Wait for `complete`, not for vectors.** `GET /rag/collections/{name}/info`
reports `indexing_status` from the collection's tracked documents: `indexing`
while any of them is still `processing` - queued or being ingested - and
`complete` once none is. `processing_count`, `indexed_count` and `failed_count`
say how many documents are in each state. A failed document is in a terminal
state, so it does not hold the collection at `indexing`; it shows in
`failed_count`. The field used to be the constant `complete`, and
`total_vectors` grows while the worker works through a batch, so a script
waiting on either queried a half-built collection
([#2486](https://github.com/vstorm-co/agenticos/issues/2486)).
`GET /kb/{kb_id}/ingestion` answers the same for one knowledge base, counting
the documents its page lists rather than everything under its collection name,
which another base may share; the knowledge base page shows that state beside
the document count. A document left `processing` keeps either answer at
`indexing` until it is deleted or, for a synced document, until its source syncs
again.

!!! danger "The task is started after the request's transaction commits"

    It is handed over with `spawn_after_commit`, **not** `spawn`, and started by the
    session itself once the row is durable.

    Dispatched any earlier it would look for the document by id, find nothing, and
    stop — leaving the upload it had already acknowledged in `processing` forever
    ([#417](https://github.com/vstorm-co/agenticos/issues/417)).

The same applies to a sync: the `SyncLog` row exists before its flow does. See
[Dispatching background work from a request](architecture.md#dispatching-background-work-from-a-request).

**Each flow builds its own engine for the vector store, and disposes it with the
flow's work.**

**One loop owns the process's pools, and everything else connects without a
pool.** The API's lifespan claims them at startup: it serves every request and
disposes them at shutdown, so it is the one loop whose connections they may
cache. The worker claims them the same way for its one loop, and so does each
ingestion child for its own. Off the owning loop `get_db_context` behaves like
`get_worker_db_context` — the process's pool-less `worker_engine`, a connection
of its own per session, closed at the end —
because it is reached from the channel loops and from an agent's embedding
resolver, each on a loop of its own
([#1079](https://github.com/vstorm-co/agenticos/issues/1079)).

An agent's knowledge search follows the same rule for its vector store: the
process store on the owning loop, and `agent_vector_engine` — pool-less —
anywhere else. It is the one vector caller that cannot know which loop it is on,
and its retrieval store is cached for the life of the process, so a pooled store
shared between two loops in one worker hands the second a connection the first
opened. Keeping the pool for the API is what bounds this: `NullPool` opens a
connection per checkout and caps nothing, where the pool queues at
`DB_POOL_SIZE + DB_MAX_OVERFLOW`.

### Parse before indexing { #parse-before-indexing }

Files added on a knowledge base's page are stored first and open in an upload
preview. **Parse** runs the collection's parser and splitter without embedding
anything, and the preview shows each file beside what it became, chunk by
numbered chunk. **Index** sends the batch on; closing the preview keeps the
files stored, to index later from the document list.

Opening a document from the list opens the same window for that one file, so a
file reads the same way before it is indexed and after: an indexed document shows
the chunks its index holds beside the original, with **JSON** for the records
themselves, and a stored one can still be parsed and indexed there. Parsed text
imported without its file shows only the text and its records.

A knowledge base's **Search** tab asks it a question the way an agent bound to it
searches: the ten closest chunks, each with its file, page and score, and the
query's words marked. Choosing a result's file opens that document.

A PDF's original is shown as its pages, drawn by the API, rather than in the
browser's PDF viewer, so the two sides scroll together: scrolling either one
brings the same place of the same page into view on the other. Each picture the
parser found is framed on its page: dashed with a clock when a model describes it
at indexing, grey when it is too small to read. A scanned page that PyMuPDF's
OCR leaves for the model is framed whole.

A preview sends nothing to a model, so choosing a model that cannot read images
does not stop a parse. Where a picture's description will go, the parsed text
shows the picture cut out of its page and the model that will describe it, and
a note above the text counts the pictures and scanned pages left for indexing.
Pictures no chunk mentions are listed above their page with the reason. While
the collection does not describe pictures, the preview says so and offers
**Open settings** to anyone who may edit the collection.

Over the API, `POST /kb/{kb_id}/documents?index=false` stores the file as
`stored` and queues nothing. `POST /rag/documents/{doc_id}/parse` answers 202
and queues a `parse-document` job, which writes the parsed-text snapshot that
`GET /kb/{kb_id}/documents/{doc_id}/parsed` serves. The document's
`parse_state` reads `parsing`, `parsed` or `failed`;
`GET /kb/{kb_id}/documents/{doc_id}` returns that one row to poll.
`POST /rag/documents/{doc_id}/retry` indexes it.

The parsed snapshot also carries `describes_pictures`, `image_model` and
`pictures`: each picture the parse found, with its page, its box on the page and
its `fate`: `pending` for one a model reads when the document is indexed,
`too_small` for one too small to read. `scan` marks a whole page with no text
layer, left for the model's OCR. A PDF's pages are listed, with their sizes, by
`GET /kb/{kb_id}/documents/{doc_id}/pages`, and
`GET /kb/{kb_id}/documents/{doc_id}/pages/{page_num}?width=` returns one page as a
JPEG between 200 and 2000 pixels wide.

Indexing parses the file again, and only then are pictures and scanned pages
sent to the collection's model. LlamaParse and Docling are billed for both
parses. The preview's chunks hold a picture's place rather than its description,
so the chunks an index stores can be cut in other places.

### Supported formats

`.txt` and `.md` are read by the built-in text reader whatever the collection's
parser is. Every other format goes to the collection's parser, and the set
follows it. A `.docx` goes to the parser when it reads Word, and to the built-in
Word reader otherwise, which keeps headings, tables (as markdown tables) and
hyperlinks to web addresses (as markdown links) in document order:

| Parser | Also reads | Needs |
|--------|-----------|-------|
| PyMuPDF | `.pdf`; `.docx` through the built-in Word reader | nothing |
| LiteParse | `.pdf`, `.docx`; images (`.png`, `.jpg`, `.tiff`, `.svg`, …); office formats (`.xlsx`, `.pptx`, `.odt`, `.csv`, `.rtf`, …) | LibreOffice **for `.docx` and the other office formats** — images are converted natively |
| LlamaParse | `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.csv`, `.rtf`, `.epub`, `.html`, images | A LlamaParse key in the organization's vault, named by the collection (`llamaparse_secret_id`). There is no deployment key |
| Docling | `.pdf`, `.docx`, `.pptx`, `.xlsx`, `.html`, `.htm`, `.csv`; images (`.png`, `.jpg`, `.jpeg`, `.tif`, `.tiff`, `.bmp`, `.webp`) | A Docling Serve registered as a service connection, named by the collection (`parser_connection_id`) |
| Vision model | `.pdf`; images (`.png`, `.jpg`, `.jpeg`, `.webp`, `.gif`, `.bmp`, `.tif`, `.tiff`); paged office formats (`.docx`, `.pptx`, `.odt`, `.odp`, …) once LibreOffice has turned them into a PDF | A vision model behind an OpenAI-compatible API, registered as a service connection and named by the collection |
| Markdown server | Docling's formats, the paged office formats, `.xls`, `.ods`, `.gif`, `.epub`; the server refuses what it does not read | A server answering the [Markdown contract](#markdown-http), registered as a service connection and named by the collection |

A `.docx`, `.pptx` or `.xlsx` is checked for an oversized or malformed archive
before any parser receives it, with the chat archive limits (`CHAT_ARCHIVE_MAX_MEMBERS`,
`CHAT_ARCHIVE_MEMBER_MAX_BYTES`, `CHAT_ARCHIVE_TOTAL_MAX_BYTES`). A very large `.pptx` or
`.xlsx` over them is now refused at parse time under LiteParse and LlamaParse too.

The backend Dockerfile installs LibreOffice and Tesseract, so office formats and
OCR work out of the box in a container. Running the backend outside Docker, an
office upload to a LiteParse collection is refused with a message naming
LibreOffice rather than failing during conversion.

`GET /api/v1/rag/supported-formats?parser=liteparse` answers for one parser.
These sets are what `DocumentProcessor` can actually route — pinned by
`backend/tests/test_supported_formats.py`, because they used to be aspirational:
a `.xlsx` was accepted, stored, given a document row and dispatched, and then
died in a worker as "Unsupported file type".

### Parser selection (RAG)

Per collection, on `/rag`, and overridable per upload — not an environment
variable. Stored on `knowledge_bases.ingestion_config`.

| Parser | Best For |
|--------|----------|
| PyMuPDF (default) | Fast local processing, text-heavy documents |
| LiteParse | Local, no key, layout-aware; reads office formats and images; markdown output |
| LlamaParse | Complex layouts and scanned PDFs; cloud, billed per page |
| Docling | Layout, tables and pages kept faithfully, with OCR, on a Docling Serve you run yourself; reads Word, Excel, PowerPoint, HTML and images too |
| Vision model | Scans, handwriting, two-column papers and PDFs with a broken text layer: a model such as dots.ocr, olmOCR or a Qwen-VL reads each page as a picture |
| Markdown server | A parser you already run (MinerU, Marker, your own) behind one small contract |

### PyMuPDF options

| Setting | Default | Notes |
|---------|---------|-------|
| `pymupdf_output_format` | `markdown` | `markdown` writes each table as a markdown table where it sits on the page, its first row as the header and the lines inside a cell joined with `<br>`; a line of plain text that would read as markdown (`# 3`, `1. Step`, `- note`, a leading `\|`) is escaped with a backslash. `text` keeps the earlier output: text blocks only, no tables. |
| `pymupdf_remove_headers_footers` | `true` | Drops running headers and footers by the rule below. `false` keeps every line. |

A collection created before this setting existed reads `markdown` on its next
ingest. Choose `text` to keep the previous output. PyMuPDF finds ruled tables
only; a table without borders stays text, and its table finder can merge a header
row or a wrapped row into one cell. A cell filled with the same colour twice, as
Word exports a shaded cell, is searched as one cell, so its fill adds no columns.
A table writes every character in its cells once: a text block that runs across
two tables keeps only its lines outside their cells, placed before the first
table below them, else after the last.

Running headers and footers are found the same way for PyMuPDF and LiteParse, line
by line in documents of three pages or more. A line is a candidate when it starts in
the top or bottom 15% of its page. Lines are the same running line when their text
is equal, or differs only in the page's own number: the page label the PDF declares,
else the page's position plus one fixed offset.

So `Spring Forum 2026 – page 3` runs, while `Day 1 – 13 May` above `Day 2 – 14 May`
does not, because two numbers change. A line runs when it is on at least 70% of the
pages with text, or of the odd or the even ones, for a book's alternating headers.

On each page, running lines are taken from the edge inward and the first line that
is the page's own stops it, so a section line repeated under a heading that changes
per page stays. The first page a running line is on keeps it, so a name that only a
running header carries stays in the document once; a line that is nothing but the
page number goes from every page.

PyMuPDF leaves a rotated page as it is; LiteParse reads it as shown, and the rule
applies. A LiteParse line is taken out only where it matches the start or end of its
page word for word; otherwise it stays.

#### What PyMuPDF reads from a page's text { #what-pymupdf-reads-from-a-pages-text }

PyMuPDF writes the structure a PDF declares about its text, never structure
guessed from how the text looks:

- **Headings** (`markdown` only) come from what the PDF says about itself. A
  tagged PDF, as Word, LibreOffice and Chrome export, names its headings in its
  structure tree (`H1` to `H6`), and those lines become headings at their level.
  A PDF whose tree names no heading uses its outline, its bookmarks: an entry
  becomes a `#` heading at its outline level on the line it points at, when that
  line holds the entry's title. A PDF with neither gets no headings; font sizes
  are not used to guess them.
- **Emphasis** (`markdown` only): bold and italic text is written `**bold**` and
  `*italic*`, and text under a highlight annotation `==highlighted==`.
- **Colour** (`markdown` only): text printed in a strong red or orange is a
  warning, `**⚠ Contains peanuts**`. Blue, grey and pale text is not, so Word's
  blue headings stay as they are. A light, clearly coloured rectangle filled
  behind a line, as Pages and a web page's `<mark>` draw a highlight, is
  `==highlighted==`; a shaded paragraph or code block is taller than a line and is
  not, and a table's shaded cells are left to the table.
- **Lists**: a line that starts with a bullet glyph, or with a small disc, circle or
  square drawn just before it as Chrome prints a list, is a list item, `- ` in
  `markdown` and `• ` in `text`. That includes Word's second-level Courier `o` and
  the Wingdings and Symbol bullets it uses below that, whether the bullet is set
  apart from the item's text or in the same line. Lines numbered `1.` or `1)` are an
  ordered list when the page numbers a line one before or after in the same column;
  one line that merely starts with a number stays text. An item whose bullet or
  number is further right than the item above is nested under it, indented by the
  width of its parent's marker; a line of other text between two lists starts the
  levels again. Drawn bullets are read where the page's drawings are, in `markdown`
  output or with pictures on.
- **Footnotes**: a footnote whose reference links to it moves right after the
  paragraph that cites it, as `[^1]` and `[^1]: note` in `markdown` and `[1]` in
  `text`. Word exports carry no such links, so their notes stay where they are.
- **Symbol fonts**: text set in Symbol or OpenSymbol, such as Greek letters and µ
  written by Word or LibreOffice, reads as the characters the page shows instead of
  Latin letters or unreadable codes.
- **Ligatures** read as their letters: `ﬂoor` is `floor` and `Konﬁguration` is
  `Konfiguration`, so a search for the word finds them. `ß`, umlauts and `œ` are
  letters, not ligatures, and stay.
- **Text drawn twice** over itself, as some tools fake bold or a shadow, is read
  once. The same words elsewhere on the page stay.
- **Invisible characters**: zero-width spaces, word joiners, byte order marks and
  soft hyphens inside a word are dropped, so the word is found as it is typed.
  Zero-width joiners and non-joiners stay, because Persian and emoji are spelled
  with them. A space that does not move the pen, as a PDF writer may draw a
  zero-width space, joins the word too.
- **Hyphenation**: a word a typesetter broke at a line's end with a hyphen
  (U+2010, as Chrome and Word print it) or a soft hyphen is one word again when
  the next line starts in lower case. A plain `-` there is often part of the word
  (`self-service`) and stays.
- **Letter spacing**: a heading set in spaced-out capitals, `Q U A R T E R L Y`,
  reads `QUARTERLY`. Four or more single letters in a row, no more than 0.6 em
  apart, count; a wider gap among them parts two words.
- **Drawing order**: a page whose file draws it in another order than it reads,
  bottom line first or each word on its own, is read top to bottom. Words on one
  baseline that continue each other become one line, and lines and blocks that run
  upward in a column are put top first. A page drawn in reading order but for one
  block keeps its order, and columns keep theirs.
- **Web links** (`markdown` only) are written `[label](url)` on the characters
  whose centre lies in the link's area, and a link wrapped over two lines is one
  link. Only addresses the [link rule](#links-in-indexed-text) allows are
  written; any other link keeps its text. A link inside a table or a heading keeps
  its text only. `text` output keeps the words without the address.
- **A bound on matching**: matching the marks above (headings, links, notes,
  bullets, highlights) to a page's lines costs about their product, so a page
  spends at most a million comparisons on it. A kind of mark that would take the
  page past that, such as thousands of tagged headings on one page, is not matched
  there, and its lines read as plain text.

### LiteParse options

| Setting | Default | Notes |
|---------|---------|-------|
| `liteparse_output_format` | `markdown` | Reconstructs headings, tables and lists — what the `markdown` chunking strategy splits on. A table cell written on several lines keeps them, joined with `<br>`, when its lines hold exactly the cell's text; a borderless cell whose box misses a wrapped line keeps LiteParse's single line. A borderless table's column of nothing goes, and a header LiteParse set in a column apart from its values joins them again; only a header over nothing beside values under no header is joined, so a sparse table's debit and credit columns stay two. `text` keeps the spatial grid. |
| `liteparse_remove_headers_footers` | `true` | Drops running headers and footers by the same rule. LiteParse's own removal is never used: it also drops body lines near the top of a page. `false` keeps every line. |
| `auto_ocr` | `true` | Runs LiteParse's cheap text-layer check per document and OCRs only what needs it. OCR dominates the cost of a parse. |
| `ocr_language` | `eng` | Tesseract codes — three letters, `+`-joined for several (`eng+pol`). A language with no pack installed reads nothing; add `tesseract-ocr-<lang>` to the Dockerfile. The packs are read where `TESSDATA_PREFIX` points, else from apt's or Homebrew's folder; LiteParse never downloads one, so OCR works without internet access. |
| `liteparse_dpi` | `150` | Higher reads faint scans, slower. |
| `max_pages` | `1000` | The setting that bounds the cost of one document; `parse_timeout_seconds` only bounds the wait. |

In `markdown` output, a PDF's web links are written `[label](url)` on the words
they cover. LiteParse's own link output is not used: it drops some links and puts
others on the line above the one they cover. The links come from the page's link
annotations instead, by the same rule as PyMuPDF: a word belongs to a link when its
centre lies in the link's area.

A paragraph is changed only where its words match its text exactly, so one that
cannot be matched keeps its text without links. A full stop or comma after a link
stays outside it, as GitHub ends an autolink. Only addresses the
[link rule](#links-in-indexed-text) allows are written. Links in tables are not
written. A page whose words and links (or highlights) would take more than a
million comparisons to match gets neither, and the search for paragraphs to mark
stops after 20 million characters, so a crafted page cannot hold a parse up.

Warnings and highlights follow PyMuPDF's rule, from what LiteParse records about
the page: a line it read in red or orange is `**⚠ …**`, and words on a
highlighter's fill are `==…==`. LiteParse gives a line the colour of its first
character, so a coloured sentence inside a black line is not marked.

A page turned by its `/Rotate`, a quarter or a half, is read as it is shown;
LiteParse alone reads it as stored, its lines reversed or its words in columns.
LiteParse writes text over a ruling, such as a table cell's border, as `<u>`; no
underline is written, as PyMuPDF writes none.

In a tagged PDF, the structure tree's headings replace the ones LiteParse judges
by size and weight: a line the tree names as a heading gets the tree's level, and
a heading line the tree does not name becomes a paragraph. A PDF whose tree names
no heading keeps LiteParse's headings.

Known limits of LiteParse that the [PDF corpus](testing.md#the-pdf-corpus) records,
each from the engine's own output: text set in a Symbol font (µ, α, Ω, °) stays as
private-use codes; two tables side by side are read as one; a borderless table's
last column can move below the text after it; a second-level list item is written
inline after its parent; a page that is only a picture yields no picture with OCR
off, so a scan read that way is refused; and a Chrome export can get stray
`<sup>` tags around words.

The [parsing benchmark](parsing-eval.md) records more: a born-digital page with an
invisible OCR copy of its text over it is read twice, and two columns that a table
interrupts are read across the table out of order.

### Docling options

Docling is a document converter you host yourself ([Docling Serve](https://docling-project.github.io/docling/usage/api_server/)).
A collection that chooses it names a **Docling connection**: a service
connection of the kind *Document parser*, with the address of the server (normally on your own network; the
platform does not restrict it to private addresses) and, when the server asks for one, a Vault key (purpose `docling`,
sent as `X-Api-Key`). A deployment-wide connection holds no key. The connection
is the collection's own, so an upload override can change the options below but
cannot choose Docling for a collection that has no connection; such an upload is
refused at once.

Choosing a new keyed Docling connection, including an import mapping, requires `connections:view`. Editing other settings while retaining the same connection, and ordinary uploads to an accessible collection, do not require this additional permission.

**Test** on the connection form checks that the address answers as a Docling
Serve and that the key is accepted, without converting anything. It reports the
server's version, "key refused", "this server requires a key", "nothing answered"
or "not Docling Serve". It never blocks Save: changing a parser moves no vector
space.

| Setting | Default | Notes |
|---------|---------|-------|
| `parser_connection_id` | none | Required while the parser is Docling. Must be an active *Document parser* connection of the Docling style that the organization may use. Was `docling_connection_id`; migration 0429 renamed it on stored collections and documents. |
| `ocr` | `false` | Turns Docling's OCR on. With it off, a scanned PDF has no text and the upload is refused with "turn OCR on". |
| `auto_ocr` | `true` | On: OCR only the bitmap areas of a page. Off: OCR every page. |
| `docling_ocr_languages` | empty | Up to eight two-letter codes (`de`, `en`). Docling refuses Tesseract's three-letter codes, so this is a separate field from `ocr_language`. Empty uses the engine's default. |
| `docling_ocr_preset` | `auto` | `auto`, `easyocr`, `rapidocr` or `tesseract`. Free text, because Docling advertises engines the server may not have installed. |
| `docling_table_mode` | `accurate` | `fast` or `accurate` table reconstruction. |
| `max_pages` | `1000` | Pages converted, from page 1. |
| `parse_timeout_seconds` | `600` | How long the platform waits for one document, at most 3000 seconds, so the refusal arrives before the job's own one-hour limit. |

Chunks keep their page numbers: Docling's markdown is split per page and the
collection's own splitter, chunk size and overlap apply to each page as for the
other parsers. A `.docx` has no pages and is read as page 1; citations treat
`.docx` as unpaged under every parser.

A document is refused, with a message that never quotes the server, when Docling
reports a failed or partly failed conversion, when it stops with an internal
error (its own log has the cause; check the OCR languages and preset), when the
key is refused, or when it has not finished within the deadline. A conversion
that is still running when the platform gives up is **not** cancelled — Docling
has no cancel — and Retry collects its result instead of submitting a second
conversion. The same applies to a worker restart or a queue retry. If the Docling
server itself restarted, it has forgotten the task and the next attempt submits
again.

Docling is given the same timeout, so a conversion that was really
running when the platform stopped waiting has usually timed out too, and Retry
then names the pages it did not finish; raising the timeout before Retry starts a
new conversion. A failure after the parse (embedding, indexing) is retried with a
new conversion, because the finished one has already been collected.

Tested against Docling Serve 1.39.0. An older server cannot name the failed
pages, and the OCR presets on offer are not checked against what is installed.

### Vision model options { #vision-model-options }

A document model such as [dots.ocr](https://github.com/rednote-hilab/dots.ocr),
[olmOCR](https://github.com/allenai/olmocr) or a Qwen-VL, served behind an
OpenAI-compatible API (vLLM, SGLang, Ollama), reads a page from its picture. It
never looks at the text layer, so a missing font map or an old OCR layer cannot
mislead it. The platform draws every page itself, sends each one to
`POST {address}/chat/completions` with the prompt, four pages at a time, and keeps
the answer as that page's Markdown, so chunks keep their page numbers. A Word or
PowerPoint file is first turned into a PDF by LibreOffice.

The connection is a *Document parser* of the style **Vision model
(OpenAI-compatible)**: the address including `/v1`, the **model** as the server
names it, and, when the server asks for one, a Vault key of the purpose
`openai_compatible`, sent as `Authorization: Bearer`. **Test** lists the server's
`/models` and reports "the server does not serve this model" when the name is not
there.

| Setting | Default | Notes |
|---------|---------|-------|
| `parser_connection_id` | none | Required. An active *Document parser* connection of the vision style. |
| `vision_prompt` | empty | What the model is asked for each page, up to 4000 characters. Empty uses the built-in prompt, which asks for Markdown with tables, formulas as LaTeX and no running headers. A model trained on a prompt of its own (dots.ocr, olmOCR) reads best with that one. |
| `liteparse_dpi` | `150` | How finely a page is drawn. A page larger than 12 megapixels is drawn smaller, since the model downsamples it anyway. |
| `max_pages` | `1000` | Pages read, from page 1. Each page is one model call, so this bounds the cost of a document. |
| `parse_timeout_seconds` | `600` | How long the platform waits for the whole document; one page may take at most five minutes of it. |

A page the model refuses fails the document and is named by its number, and so
does a page the model stopped at its output limit (`finish_reason: length`),
whose text would be incomplete. A picture larger than 50 million pixels is
refused before it is decoded, and so is a multi-page picture whose pages add up
to more than 200 million. An
outage, a busy server or an answer that is not a chat completion is retried by
the queue. A model that answers a page with nothing leaves that page empty. The
model's answer is untrusted text: it never reaches a log line or an error
message.

### Markdown server options { #markdown-http }

A server answering this contract can be any parser you already run, or a thin
adapter in front of one (MinerU, Marker, an olmOCR pipeline):

- `GET {address}/health` answers `200`, optionally with
  `{"name": "...", "version": "..."}`.
- `POST {address}/parse` takes the file as the multipart field `file` and the
  options as the JSON field `options`: `{"max_pages": 1000, "ocr": false,
  "language": "eng"}`. When the connection has a key, it is sent as
  `Authorization: Bearer <key>` (Vault purpose `document_parser`).
- It answers `{"pages": [{"number": 1, "markdown": "..."}, ...]}` in reading
  order. A document with no pages, such as a spreadsheet, may answer one page.

A `401` or `403` is a refused key, a `408`, `429` or `5xx` is an outage the queue
retries, and any other `4xx` is the server's refusal of the document, which ends
it. **Test** calls `/health` and reports the version it names.

| Setting | Default | Notes |
|---------|---------|-------|
| `parser_connection_id` | none | Required. An active *Document parser* connection of the Markdown style. |
| `ocr` | `false` | Sent as `options.ocr`. Whether the server can is its own answer. |
| `ocr_language` | `eng` | Sent as `options.language`. |
| `max_pages` | `1000` | Sent as `options.max_pages`; pages past it are dropped. |
| `parse_timeout_seconds` | `600` | How long the platform waits for the answer. |

### Parse cost { #parse-cost }

What a parse costs the worker, measured on two PDFs of this site printed by Chrome:
the capability reference (112 pages of text, tables and code) and the screens page
(80 pages, 122 screenshots, 44 MB). Each number is the median of three parses, each
in a fresh process, on an AMD Ryzen 5 5600G under WSL with PyMuPDF 1.28.2 and
LiteParse 2.21.5, OCR off. With description on, the describer answered at once, so
the time is the parser's own; each picture's model call comes on top of it.

| Document | Parser | Description | Time a page | Peak memory | Pictures |
|----------|--------|-------------|-------------|-------------|----------|
| Text, 112 pages | PyMuPDF | off | 75 ms | 275 MB | - |
| Text, 112 pages | PyMuPDF | on | 80 ms | 280 MB | 7 |
| Text, 112 pages | LiteParse | off | 15 ms | 320 MB | - |
| Text, 112 pages | LiteParse | on | 25 ms | 350 MB | 11 |
| Screenshots, 80 pages | PyMuPDF | off | 7.5 ms | 335 MB | - |
| Screenshots, 80 pages | PyMuPDF | on | 290 ms | 860 MB | 122 |
| Screenshots, 80 pages | LiteParse | off | 3 ms | 325 MB | - |
| Screenshots, 80 pages | LiteParse | on | 45 ms | 385 MB | 122 |

Peak memory includes the about 210 MB a worker process holds before it opens the
file.

Against the release before tables, headers and figures were read (1.118.1),
PyMuPDF's text pages cost 57 ms instead of 75, and its screenshots with description
on 165 ms a page and 680 MB instead of 290 ms and 860 MB: it now draws what lies over
each picture and renders pictures that overlap as one. That sends 122 pictures to
the model instead of 202, and a model call takes far longer than the render it
replaces. With description off the picture work is skipped, and LiteParse reads the
page's colours, shapes and structure tree for about 40 MB more.

The measurement found two costs, both fixed before release: reading a tagged PDF's
figures copied every picture (12 s for the 80 screenshots, now 0.2 s), and code
chips on a web page were described as pictures (163 calls to the model for the
capability reference with LiteParse, now 11).

### Chunking configuration

Per collection, alongside the parser:

| Setting | Default | Description |
|---------|---------|-------------|
| `chunk_size` | `2500` | Maximum characters per chunk |
| `chunk_overlap` | `200` | Characters of overlap; must be smaller than `chunk_size` |
| `chunking_strategy` | `recursive` | Strategy: `recursive`, `markdown`, `fixed`, `structured` |

**Strategy comparison:**

| Strategy | Best For |
|----------|----------|
| `recursive` | General text; splits on paragraph, then line, then word, then character |
| `markdown` | Markdown/structured docs; splits at heading boundaries, then by size within each section |
| `fixed` | Uniform chunk sizes; splits on line ends only, so a long line is emitted whole |
| `structured` | Documents with tables, lists and code; packs whole blocks and splits an oversized one along its own rows, items or lines. Shown as **By document structure** |

The first three come from `app/services/rag/_splitters.py`, which replaced
`langchain-text-splitters` in [#158](https://github.com/vstorm-co/agenticos/issues/158)
— the eight packages behind it included `langsmith`, a second hosted-telemetry
SDK in a platform that standardised on Logfire.

Three things about them are worth knowing before tuning the numbers:

- **`chunk_overlap` is a ceiling, not a guarantee.** A chunk repeats as much of
  the one before it as still fits under `chunk_size`, which is frequently less
  than the setting and sometimes nothing at all.
- **A piece with no separator left is emitted whole, not cut.** `fixed` splits
  on line ends only, so a 4 KB line becomes a 4 KB chunk; the splitter logs a
  warning rather than handing the embedding model something it will reject. The
  warning means *over* `chunk_size` — a line of exactly `chunk_size` characters
  is within the limit and passes silently.
- **`markdown` keeps the heading in the chunk**, and until #158 it applied
  neither `chunk_size` nor `chunk_overlap` — a 50 KB section between two `##`
  was one chunk. It now runs the recursive splitter over each section, so both
  settings mean on this strategy what they mean on the others.

Before any strategy reads a page, control characters are removed from it: a
carriage return becomes a line feed, and NUL, vertical tab and the rest of Unicode
category `Cc` except tab and newline are dropped. No-break spaces, private-use
characters and indentation stay. `markdown` keeps every line exactly as written.

#### Links in indexed text

One rule decides which link addresses reach a document's indexed text: `http`,
`https` and `mailto`, at most 2048 characters. The PyMuPDF and LiteParse link
layers, a picture's link and a Word document's hyperlinks are written through it,
and every markdown page, whether Docling, LlamaParse or an uploaded `.md` wrote
it, is held to it before chunking: a link or picture reference to any other
address (`javascript:`, `data:`, `file:`, a path relative to a document nobody
has) keeps its label alone. Code spans and code blocks are left as written.

#### By document structure

`structured` reads each page into its blocks first - headings, paragraphs, lists,
tables, code, footnotes, HTML and quotes, through the markdown parser the console
uses - and cuts between them rather than through them
(`app/services/rag/_structured.py`).

- **A heading never ends a chunk.** It travels with the block below it.
- **Whole blocks are packed** up to `chunk_size`, which is a hard ceiling.
- **A block longer than a chunk is split along its own seams.** A table splits
  between rows with its header row repeated in every piece, a list between items,
  a code block between lines with its fence reopened and closed. A paragraph goes
  through the recursive splitter. A single row, item or line longer than a chunk
  is cut as text, with a warning.
- **Overlap is whole blocks** from the end of the previous chunk that fit
  `chunk_overlap`; a table and a piece of a split block are never repeated.
- **Links and pictures are never cut**, and chunk text is sliced from the page,
  so nothing is rewritten.

Whether a page is read as markdown depends on where it came from, not on what it
looks like: a `.txt` upload, LiteParse's `text` output and PyMuPDF's plain text
output are read as plain paragraphs separated by blank lines, so a `#` or an
indented line in them is text. The other parsers and `.md` uploads are markdown.

Chunk boundaries are what a search matches against, so a collection ingested
before that change keeps the chunks it was ingested with. Re-upload a document,
or re-run `uv run agenticos cmd rag-ingest`, to re-chunk it.

**How many chunks a document has decides how long storing it takes, but no longer
how many round trips.**

`insert_document` writes them 200 rows to a statement (`executemany`, which asyncpg
pipelines). It used to issue one `INSERT` per chunk in a Python loop inside one open
transaction — so a 200-page PDF at the default `chunk_size` was one to three
thousand sequential round trips: five to fifteen seconds against a managed Postgres
at 3-5ms, before a single embedding was paid for
([#950](https://github.com/vstorm-co/agenticos/issues/950)).

It is batched rather than one statement for the whole document because the parameter
list is held in memory and each row carries its embedding rendered as text — at 3072
dimensions, tens of kilobytes a row.

**An override is checked against the merged pair, not against its own value.**

A per-upload `ingestion` field carries only what it changes, so `chunk_overlap: 4096`
sent to a collection chunking at 2500 is two individually legal numbers and one
configuration that repeats almost everything it advances past.

The merge re-validates, and the upload is refused with a **400** naming both settings
in `details.fields` — before the file is stored and before a document row exists, so
there is nothing to retry or clean up.

It answered 500 with an empty `details` until
[#874](https://github.com/vstorm-co/agenticos/issues/874): the merge raised a raw
Pydantic error, which reaches no handler. The same pair sent as a collection's own
configuration was always refused with a 422, because there it is a field of a JSON
body and FastAPI validates it before the route is entered.

Both refusals name the same fields, `ingestion_config` for the pair rule and
`ingestion_config.chunk_size` for a setting of its own — so the form marks one
place whichever entry point refused. (The pair rule names the object because
Pydantic attributes a `model_validator(mode="after")` to neither of the two
fields it is about.) The 400 named its fields under `details.errors` until
[#882](https://github.com/vstorm-co/agenticos/issues/882), in Pydantic's own
error format, which nothing on the frontend read: the sentence reached a toast
and no input was ever highlighted.

### Embeddings — the model, whose endpoint answers, and whose key pays

All three are decided **per collection**, not per deployment, by
`app/services/embedding_resolution.py` over the catalog in
`app/core/catalog/embedding_providers.json`:

| | |
|---|---|
| **Model and width** | Recorded on the knowledge base at creation (`embedding_model`, `embedding_dim`) and never changed afterwards — `PgVectorStore` writes `embedding vector(N)` once, so a second model either cannot be written or is silently compared against vectors from another space. A new collection chooses one of the models its provider serves; there is no deployment default. |
| **Provider** | Which provider serves that model (`embedding_provider`). **Changeable**, unlike the model: the same model at the same width produces vectors in the same space wherever it is served from, so `PATCH /kb/{id}` moves a collection between providers and leaves everything already indexed valid. |
| **Credential** | The vault key chosen on the collection (`embedding_secret_id`), which is what the organization is billed for, and which must be a key **for that provider**. There is no deployment-wide embedding key: a new personal or organization collection has to name one, and a collection without a usable key refuses to index or search until it has one. The `ollama` provider is **keyless** - an Ollama on the deployment's own network - so a collection on it names no key and is refused if it tries to; it names a **service connection** instead (`embedding_endpoint_id`), a row under Knowledge → Integrations that carries the address, the organization's own or a deployment-wide one the app admin registered. The custom `openai_compatible` provider is reached the same way, and its key lives on the connection ([below](#a-custom-openai-compatible-endpoint-and-the-test)). An **app-scoped** collection belongs to no organization and so has no vault to name a key from; it may embed only through a keyless provider at a deployment-wide connection, and choosing a keyed one for it is refused where the provider was chosen. |

#### What is embedded and keyword-scored { #what-is-embedded-and-keyword-scored }

A chunk is stored with its links, so an agent can give the address to the user
and a citation shows it. A link's address says nothing about what the passage
means, though, so the text that is embedded is the chunk without addresses:

- `[the pricing page](https://example.com/p?utm_source=mail)` is embedded as `the pricing page`;
- an autolink such as `<https://docs.example.com>` loses its brackets and keeps the address, which is the only text it shows;
- a Markdown backslash escape loses its backslash, so `1\. Step` is embedded as `1. Step`.

Images, inline HTML, code, and reference-style links and their definitions are
embedded as written. A chunk from a `text` page is embedded as stored. A link cut in
two by the `recursive` or `fixed` strategy is not recognised and stays in the
embedded text.

A new chunk records these rules in its metadata (`embedding_text`, now `2`). A
chunk stored before has no record and was embedded as its stored text, so the
embedding **Test** re-embeds it as stored and it keeps passing; re-ingest the
collection to leave its link addresses out of its embeddings. Hybrid search scores
every chunk on the same text without addresses at once, since no stored score has to
agree with it.

#### A custom OpenAI-compatible endpoint, and the Test { #a-custom-openai-compatible-endpoint-and-the-test }

The catalog entry `openai_compatible`, shown as **Custom (OpenAI-compatible)**, lists no
models. It embeds through any OpenAI-compatible endpoint the organization registers as a
**service connection** (Knowledge → Integrations → **Add server**, API style
*OpenAI-compatible*), and the model is typed as free text.

The connection may carry an organization Vault key (purpose `openai_compatible`): only
an organization-owned connection can hold one, and binding a key lends it to every
collection on the connection, so choosing it needs `secrets:view` on that key. A
connection requires a key if one was given at creation or added later, and removing the
key from a keyed connection is refused. A deployment-wide connection is keyless. A
deleted key makes the connection refuse by name instead of sending requests without it.

Naming a keyed connection for a collection, a move or a Test needs `connections:view`,
since every call spends its key; a Member without it can use keyless connections only.

A custom endpoint may serve any model, so nothing about it can be assumed. Two Tests keep
a collection's vector space from moving by accident:

- **Creating a collection.** **Test** makes one call on a fixed text and measures the
  width, which must be between 1 and 4000 (the index limit). **Create** stays disabled until
  the Test of the exact endpoint and model in the form has passed. There is no override on
  create.
- **Changing one.** Any change that could move the vector space needs a passing Test of the
  new values or a confirmed unverified save: a provider, key, endpoint or model change on a
  knowledge base, and an address or key edit on an embedding connection. Renaming a
  connection, pausing it, or editing an OCR connection needs none.

What a Test does:

- It re-embeds up to **3 stored chunks** of each affected knowledge base - the two shortest
  of at least 100 characters, and the longest - one request each, through the new
  settings. The vectors are normalized and compared with the stored ones; it passes if the
  lowest cosine similarity is **0.995 or higher** and the widths match exactly.
- If the first comparison fails it is **repeated once** before the Test fails.
- A knowledge base with nothing stored has no chunk to compare, so one call on a fixed
  text checks only its width, which was fixed when it was created. A connection shared by several
  knowledge bases tests each of them, in its own scope, and the result names every one.
- Before it runs, the dialog shows the number of **probes**, each one billed embedding call (`GET .../estimate`), and
  twice that is the most it can make. Failure is a normal answer, not an error, naming the
  cause per knowledge base: `unreachable`, `key_refused`, `model_unknown`, `wrong_width` or
  `vectors_differ`.
- A pass returns a **token valid for 10 minutes**, bound to the exact values tested: the
  connection, address, key and the key's generation, model, measured width and the
  knowledge bases that passed. Changing any value, rotating the key, or attaching another
  knowledge base to the connection voids it. The server does not test again on save, so
  saving costs nothing.

**Save without testing** sends `unverified: true` after a confirmation. It is audited as
`knowledge_base.embedding_changed_unverified` or `service_connection.updated_unverified`,
with the previous and new settings that are not secret. There is no revert and nothing is
stored beyond the audit entry. A tested move of a knowledge base is allowed even when its
collection is shared with other knowledge bases; an unverified move is refused when the
collection is shared and its settings would differ from the others'.

Paid embeddings under a run cap, and keyed custom endpoints paid by an organization with a dollar cap,
require a priced model and valid usage reporting. If an endpoint later omits or corrupts usage,
the partial receipt is retained and the job stops before another batch or file; the policy refusal is
not automatically retried. Uncapped and keyless endpoints can still return valid vectors with partial
cost information. Ingestion and sync budgets still admit a job/window of work, so already admitted
work can overshoot a cap; partial receipts cannot reveal unknown provider fees.

A connector sync's embedding spend records which sync it came from, scheduled or
started by hand. [Housekeeping](governance.md#housekeeping) reads that link to
estimate what a knowledge base's scheduled syncs cost and what a less frequent
schedule would save. When a sync's log is deleted, its spend keeps the amount
and loses the link.

A model the catalog does not price - a self-hosted `bge-m3`, or a gateway's own name for one - is
priced on its connection: **Price (USD per 1M tokens)** when adding or editing the server,
`price_per_million_tokens` in the API, `0` for an endpoint that charges nothing. The price is
applied to input tokens, takes precedence over the catalog price, holds for every collection on the
connection and the Test, and can be changed without a Test because it moves no vector.

The connection must carry an organization’s vault key. Setting, clearing or moving a priced connection to a different
address or key requires `budgets:manage`. The same permission applies when testing such a move.

An indexed embedding response must identify each input exactly once. Shuffled indices are put back
in input order; duplicate, mixed, null or out-of-range indices are refused. Compatible endpoints
that omit every index retain their existing array-order contract.

Limitations:

- A failed Test has no way forward but a new knowledge base: there is **no rebuild** of an
  existing index onto another model.
- Each keyed Test call checks the paying organization's monthly cap and records its reported
  embedding usage before returning or retrying, including a failed comparison or a cancelled
  request. A model with neither a catalog price nor a connection price cannot run under a dollar cap; missing usage remains explicitly
  partial and stops further capped calls. Concurrent calls already admitted may overshoot the
  cap. Cancellation waits for bounded settlement; a lost provider response or process failure
  cannot reveal unknown fees. Settlement never replays a request after cancellation or a receipt failure.
- A key rotated in place in the Vault after a save is **not tested again** - the same key id
  still passes.
- A Test samples **3 chunks**. An endpoint that matches those and differs elsewhere is not
  caught.
- Chat, speech and image providers do not use service connections yet.
- The platform MCP tool `create_knowledge_base` cannot create a custom knowledge base: it
  has no probe token. Use the console.

Which knowledge base a collection name resolves to is itself a tenant question.
`collection_name` is indexed but **not unique** — two organizations can name a
collection the same thing and share one vector table — so resolution is scoped
to the organization the embedding is *for*: the ingesting flow's, the searching
agent's. Picking whichever row the database ordered first would resolve another
tenant's model and unseal *their* vault key for this request, billing them and
running this organization's text through their credential
([#913](https://github.com/vstorm-co/agenticos/issues/913)). A shared name
therefore resolves each organization's own configuration, falling back to an
app-scoped collection but never to a third tenant's.

The fallback is an app-scoped base only: a personal base outside any
organization has no organization either, but it is one person's
([#2537](https://github.com/vstorm-co/agenticos/issues/2537)).

A sync source records the knowledge base it syncs into (`knowledge_base_id`), not
only a collection name, and only that base lists, runs and shows the history of it.
A source added from a base's **Sync** tab records that base, so two bases sharing a
name each keep their own sources. A route that points a source at a collection by
name records the base the name resolves to for the caller's organization, the
resolution above, and checks write access to that base.

`rag-source-add` records the organization base it checked, and `--knowledge-base`
names one when several of the organization's bases hold the name
([#2551](https://github.com/vstorm-co/agenticos/issues/2551)).

A source with no knowledge base does not sync. The upgrade that added the column
gave each existing source the base its sync wrote into before, and deactivated a
source whose collection no base of its organization or of the deployment holds,
logging its id: point it at a knowledge base and set `is_active` back to true to
sync it again. It also logged each
source it left on a member's personal base while the organization has an org base
of the same name, which is where such a source synced before: move it if it
belongs to the organization's base.

!!! warning "One collection name is one embedding space"

    Resolving per organization is only safe because every row on one collection
    name agrees on how it embeds. A knowledge base created against a name that
    already exists **adopts** that collection's model, width, provider and vault
    key, and an explicit choice that disagrees is refused rather than quietly
    overridden. Without that, one physical table could hold two embedding
    spaces: pgvector refuses the comparison outright where the widths differ,
    and where they happen to match it ranks one model's vectors against
    another's and answers with plausible nonsense.

The provider used to be hardcoded: every request went to `openrouter.ai`,
so an organization holding an OpenAI key could not use it, a
key moved to another account meant recreating the collection and re-ingesting
every document into it, and nothing stopped a collection sending one vendor's
credential to another vendor's address. The catalog is also what
`GET /rag/embedding-models` answers with, so the create form offers the models a
provider can actually serve — it used to offer every model this build knew a
*width* for, three of them sentence-transformer weights nothing here can call.

For hosted embeddings, select an organization Vault credential for OpenRouter, OpenAI, Mistral, or Amazon Bedrock. Gemini embedding models are available through OpenRouter. Bedrock uses the AWS access key, optional session token, and region stored in the credential. The region must serve the selected model or inference profile, and the credentials need `bedrock:InvokeModel`.

A Bedrock call that is refused before any work is done - throttled, a 503, no connection - is repeated up to three times within about eight seconds, and costs nothing until it is answered. A call that stays throttled fails as `rate_limited`, and an agent is told that the knowledge base is busy, not empty. A read timeout or another server error is not repeated, because it may have been billed.

Knowledge bases send extracted text to Titan, Cohere Embed, Nova Multimodal, and TwelveLabs Marengo. Select a geographic inference profile explicitly when the model uses cross-region inference. For example, `eu.cohere.embed-v4:0` routes within the EU from a supported region. Marengo 2.7 requires a geographic profile for synchronous requests. Adjust chunk sizes for models with short text limits. Cohere Embed v3 accepts up to 512 tokens, and Marengo 2.7 and 3.0 accept 77 and 500 tokens respectively.

An OpenRouter collection can name its own **endpoint** (`embedding_base_url`),
such as the regional `https://eu.openrouter.ai/api/v1`. A regional endpoint
serves a subset of the catalog, and only it knows which, so
`GET /rag/embedding-models/openrouter?base_url=…` asks it and answers with the
catalog's models it lists. The catalog still supplies the width, because the
listing states none. The create form offers that narrower list, and the service
refuses a collection whose model the endpoint leaves out, on `embedding_model`
when it is created and on `embedding_base_url` when an existing one is moved.

An endpoint that cannot be asked is not taken as a refusal: the form lists the
whole catalog and says it is unconfirmed. A model the endpoint does not serve
used to be accepted and then failed every upload with OpenRouter's "No endpoints
found supporting your data region", stored as a generic hint to check the key;
a 404 from an embedding endpoint is now stored as the model it does not serve.

The key is validated at creation. A key another organization holds, one of the wrong
purpose, or one the chooser cannot themselves see is refused there, where the person
choosing can fix it.

That last one is why binding needs `secrets:view` on the key and not only
`collections:edit` on the collection: **binding a key is lending it**, since the
collection's embeddings bill it for everyone who can write the collection.

The picker only ever offered keys the chooser can see — but the API takes an id, and
an id is guessable. Until [#912](https://github.com/vstorm-co/agenticos/issues/912)
a Member could bind another member's **private** key by supplying its UUID.

A key they cannot view is refused as one the vault does not hold, so the refusal
cannot enumerate somebody else's private secrets.

At embed time nothing is refused by the resolver: a chosen key that has since
been deleted, cannot be unsealed, or does not hold an API key resolves to *no*
key, because *whose key pays* must never decide *whether the collection's row can
be read*. The embedding client then refuses the index or the search with a
message naming the collection, its provider and which of those happened — there
is no deployment-wide key to fall back to, so the refusal never advises a
variable.

That degradation is announced rather than assumed. The resolution carries which
of the five sources it landed on, and ingestion writes every degraded one into
the worker's log, a collection that simply names no key included. Before
issue #306 the ingestion worker was the one caller that never asked the resolver
at all, so every uploaded document was embedded with the deployment's model and a
deployment-wide key whatever its collection had chosen; that key is gone.

### Vector storage
Vectors are stored in **pgvector** using the existing PostgreSQL database.
No additional services needed.

**One table per collection, created at runtime.**

The store issues `CREATE TABLE IF NOT EXISTS rag_<collection>` the first time a
collection is written to, so those tables exist in the database and in nothing else.
No model declares them and no migration creates them, because a deployment holds as
many as somebody has made knowledge bases.

Alembic does not own them, and `alembic/env.py` says so through `include_name`.
Without that, `make db-check` read every one as a table the models had dropped, and
failed on any database that had ever ingested a document.

The predicate lives in `app/db/vector_tables.py`, and it is narrower than the prefix
on purpose: `rag_documents` *is* a model table, and excluding it would have turned
the gate off for the one table ingestion writes through.

The store answers the same question with the same predicate: `list_collections`,
which is what `rag-collections` prints, reports a `rag_` table only when no model
declares it. Matching the prefix alone had it reporting `rag_documents` as a
collection called `documents` — one nobody created, whose "vector count" was the
number of ingested documents, and which any caller could then ask to search.

#### What a collection may be called

A collection name is a string a caller chooses and the store builds identifiers
out of, so **one function decides whether it is usable** —
`validate_collection_name` in `app/db/vector_tables.py`. Four refusals, each a 400:

| Refused | Because |
|---|---|
| Not a bare identifier — `foo-bar`, `2024_reports`, anything with a space or a quote | The store interpolates the name into DDL unquoted. A leading digit only *looks* safe: the `rag_` prefix supplies the letter the name is missing. |
| Any upper case — `Handbook` | Postgres folds an unquoted identifier, so `Handbook` and `handbook` are one table. Nothing above the database can see it: names are compared as whole strings everywhere else, so the two are two rows the platform believes are two collections. Refused rather than lower-cased — storing a name the caller did not type is exactly the reinterpretation this rule exists to avoid. |
| Longer than 45 characters | Postgres keeps 63 bytes of an identifier and truncates the rest silently. `rag_<name>` fits at 59, but `rag_<name>_embedding_idx` does not, and the bound is the longest identifier — not the shortest. |
| `all` | Reserved. |
| A table the models own — `documents` | See below. |

Two of these are the same failure reached differently, and both are worth a
sentence. The **length bound** is the one that reads as pedantry and is not.

Two collections agreeing up to the truncation point are **one object**:

- **One table**, if the name was too long — so either organization's `DROP` destroys
  the other's vectors, and every search crosses between them.
- **One index**, if only the index name was, which is quieter:
  `CREATE INDEX IF NOT EXISTS` finds the first collection's index already there and
  builds nothing, leaving the second unindexed at whatever width the first was built
  at.

Nothing above the database can see either, because a collection name is compared as
a whole string everywhere else.

Which is also why **case** matters: a spelling is a shorter road to the same shared
table, and refusing upper case closes a second one with it. `_collection_exists`
compared `rag_Handbook` against `information_schema.tables`, which stores the folded
name, so it never matched and `search`, `get_documents` and `get_document_chunks`
answered **empty** for any collection with a capital in it.

That path is gone rather than fixed: such a name is now refused where the table name
is built, before anything can ask.

**A collection may not be named after a table the models own**, which is the
runtime-table predicate read a third way — asked of a name before its table exists.
Refused both at the API and in the store itself, because `rag-drop <name>` reaches
the store with no route in between. The name that made this necessary is
`documents`: prefixed, it *is* the tracking table, so dropping such a collection
aimed `DROP TABLE IF EXISTS` at every organization's ingestion history. The refusal
is derived rather than listed, so a `rag_`-prefixed model table added later is
covered, and a collection called `documents_archive` — which a literal exclusion
would have taken with it — is not affected.

**And the name has to be free.**

The vector namespace is deployment-global: two knowledge bases holding one collection
name share one table. So a name already held outside the caller's reach is refused
with a 409 — `CollectionAccessService.claim`, which `POST /kb` and
`POST /rag/collections/{name}` both call.

Only one of them used to. `POST /kb` wrote whatever `collection_name` it was sent, so
a member with `collections:edit` could aim a knowledge base at another organization's
vector table and then read and write it through every gate afterwards — because a
collection resolves through whichever knowledge base the caller *can* read, and now
one of them is theirs.

A name a caller does not supply is derived from the display name plus six random hex
characters, and is claimed on the same path rather than trusted for being random.

**Nor is a name holding content no base owns.** `rag-ingest` writes tracking rows and
a `rag_<name>` table with no knowledge base and no organization. So `claim` refuses a
name no base holds while it has unfiled rows describing chunks of any tenant but the
caller's organization, or a vector table with such chunks. A member with
`collections:edit` used to be able to create a base on an operator's collection and
delete it, dropping the operator's chunks with it
([#2747](https://github.com/vstorm-co/agenticos/issues/2747)). A name a base holds
is not checked: the caller may write every holder, and could delete or clear them all
anyway. An app admin may adopt such a name; a failed row with no vector id describes
no chunk and does not hold it. A `rag-ingest` killed mid-file leaves a `processing`
row that holds the name until an app admin adopts it or runs `rag-drop <name>`.

Content arriving *after* a base claims the name cannot be refused here, so the
teardown spares it instead: the last holder's table stays while it holds an unfiled
chunk the base does not take, as described under deleting a base below.

**And a name mid-teardown is not free either.** Dropping a collection removes its
knowledge-base rows in the request but drops the physical `rag_<name>` vector table
only *after* the request commits, handed to a durable worker — so a rollback keeps
the table beside the rows it restores, and a process that dies mid-cleanup does not
orphan it. Between that commit and the drop the name has no row but its table still
holds the old tenant's chunks, so `claim` also refuses a name reserved in
`collection_teardowns` — a row committed *with* the delete and cleared once the table
is gone. Without it, a claim in that window would have `CREATE TABLE IF NOT EXISTS`
adopt the lingering table and read another tenant's data (#1362). An **upload** to a
reserved name is refused on the same grounds: `RAGDocumentService.dispatch_upload`
checks the reservation before it creates the collection, so an ingest slipped into the
window cannot recreate the table the drop is about to destroy and lose its own chunks
to it (#1364). The **worker** ingestion paths — a sync, a retry — check it too, at the
`still_wanted` gate right before the vector write, so a sync into a cleared default
(whose row the clear keeps) stops rather than repopulating a table being dropped
(#1382). Both are best-effort reservation checks rather than lock-held serialisation.
A write filed under a base relies on them and on its base and row locks, and closing
the last narrow window is left to #1382. A chunk write with no base holds the teardown
lock through its commit, as described under the last holder's teardown below.

A reservation whose drop never ran — lost to a crash between the commit and the
dispatch, or to a drop that fails for good — would block its name forever, since
nothing else reattempts it. An **hourly sweep** (`teardown-reservation-sweep`) reaps
those: for any reservation older than an hour it retries the drop and releases the
name, so a name is not lost for good because one worker run was (#1364).

**A default base is cleared, not deleted.** Dropping a default collection keeps its
knowledge-base row — the org keeps a usable default — but its vector table is dropped
all the same, so the documents deleted with it stop being searchable rather than
lingering in a table nothing lists (#1361). A search reads the absent table as empty
and the next upload recreates it. The table is spared only when a sibling base still
holds the same name, since the vector namespace is not tenant-unique and dropping it
would take their chunks too (#913). Then only the dropped base's own document rows and
files go, and its chunks are removed from the kept table, as for a deleted base below.
Unfiled document rows of the base's organization (uploads from before documents
recorded their base) go too, with their files and chunks, unless another base of that
organization holds the name and still lists them. A drop used to delete every
document row under the name, another organization's included (#2560).

`rag-drop <name>` goes through the same teardown. It used to drop the vector table
directly, with no reference check, lock or reservation, and left the document rows
behind, so it could destroy a table another base still used. Now it clears the one
base that holds the name, or drops a name no base holds (one `rag-ingest` filled) with
its document rows. When several bases hold the name it refuses and lists their ids;
`--knowledge-base <id>` names the one to clear, and the table stays for the others.
A worker drops the table and removes the files after the command commits (#2560).

The last holder's table goes whatever it holds: the operator asked for the drop, and
owns the content a console delete would spare (#2747).

`documents` was also the **default** collection, so the CLI quickstart used to aim
at the tracking table; the default is now `default`. A knowledge base created with
the old name before this landed still exists and is still deletable, but nothing
can be ingested into it — delete it and create one under another name. Nothing is
lost in doing so: an ingest into that collection has never succeeded, because
building the vector index on a table with no `embedding` column fails.

Deleting a base detaches and deactivates exactly the sync sources that record it, whoever
else holds the name. They keep their connector configuration, but require an explicit
reassignment and reactivation before syncing again; another base with the same name does
not inherit them. Clearing a default base detaches and deactivates its sources too: its
row stays, but a source left on it would sync the dropped content back. CLI ingestion
refuses a name reserved for a queued drop until cleanup releases it.

### Who may reach a collection

Collections are not global, and nobody inside an organization is an "admin" for
this purpose — there are no roles on a route here, only permissions
([permissions](permissions.md)).

A collection has two names. One is the vector table the chunks live in, which is a
string any caller can type into a URL; the other is the `knowledge_bases` row that
owns it, and only that row knows an organization. **The row is the authority**: every
`/rag` and `/kb` route resolves the name through it, in
`app/services/collection_access.py`, before touching a vector, a document or a sync
source. The listing and the per-resource routes read the rule from that one place,
because it was two copies of it — `/rag/collections` filtering by organization while
`/rag/collections/{name}/info` did not — that once let one tenant read another's.

Three scopes on the row, and no fourth:

| Scope | May read | May write |
|---|---|---|
| `personal` | its owner | its owner, while a member of the organization it was made in |
| `org` | `collections:view` reaching the row | `collections:edit` reaching the row |
| `app` | anybody in the deployment | the deployment superadmin (`is_app_admin`) |

An app-scoped base belongs to no organization, and the schema keeps it that way: its
`organization_id` is always empty. So an agent cannot bind one - publish refuses it
as it refuses any collection outside the publisher's organization - while a
workflow's Knowledge search node, which asks only who may read it, can search it.

"Reaching the row" is `resolve_access`, the same decision every shareable resource
takes: the caller's scope for that permission, widened by any explicit grant on that
one collection. A grant widens what a role allows and never narrows it, so **a Viewer
holding an explicit `edit` grant can manage that collection** — the case a role gate
would refuse before ever looking. That is why the per-resource routes carry no
`require(...)` and hand the decision to the service instead.

What that buys, per operation:

| | |
|---|---|
| Search — `POST /rag/search`, and the agent's retrieval tool | `collections:view`. Every collection named is resolved before the first vector is read, and one the caller cannot reach refuses the **whole** search rather than being quietly dropped from it |
| Read — listing collections and documents, collection stats, a document's parsed text or original file, sync and ingestion logs | `collections:view`, and each answer holds only the collections that caller can reach |
| Create — a new collection or knowledge base | `collections:create` |
| Write — dropping a collection, uploading, ingesting, retrying, deleting a document, configuring or cancelling a sync source | `collections:edit` |
| `POST /rag/sync/local` | The one exception, and it keeps `is_app_admin`: its `path` names a directory on the **server** rather than anything a tenant owns, so opening it to `collections:edit` would hand every member a read of arbitrary server files, ingested into a collection they can then search |

A refusal is reported as **"Collection not found"**, with the same message and details
an absent collection produces. Anything else turns the API into an oracle: these names
are derived from what people call their knowledge bases, so confirming that
`acme_handbook_d1fac1` exists somewhere is already information.

**Within a collection there is no per-document isolation.** Access is decided at the
collection, so reaching one reaches every document in it — which is the thing to weigh
when deciding what to ingest where.

Search identifies chunks by document, page and chunk number. Repeated hits for
the same chunk are combined, with at most one fusion vote per ranked list.

Older chunks without page metadata retain their document-local numbering. When
the chunk number is missing, the text supplies a fallback within the known
document and page. Existing documents need no re-ingestion.

### Archiving a knowledge base { #archiving-a-knowledge-base }

A base nobody uses can be archived instead of deleted
(`POST /kb/{id}/archive`, with write access to it). Archiving deletes nothing:
documents, files, vectors, sync sources and their configuration are kept. While
it is archived:

- it is read-only. Uploads, retries, manual syncs, settings changes and an
  embedding test are refused with "Restore it first". Documents stay readable
  and downloadable, and the base, its documents and its sources can still be
  deleted;
- its scheduled syncs and knowledge-gap grouping do not run. A sync queued
  before the archive ends without syncing, and so does a document upload
  accepted before it: the document fails with a reason, and retrying it after
  a restore reads it;
- agents that bind it keep the binding and skip it at run time, as they skip a
  base that is gone. Their specs are not changed, and publishing with the
  binding is allowed. The Builder and the agent page say the base is archived
  and offer **Restore** and **Unbind**;
- pickers, `GET /kb` and the platform tools that list bases leave it out;
  `GET /kb?include_archived=true` lists it.

Before archiving, `GET /kb/{id}/archive-impact` names the live agents that bind
the base, among those the caller may inspect, and counts the rest. The default
base cannot be archived. `POST /kb/{id}/unarchive` restores the base as it was:
agents search it on their next run, and an overdue source syncs on the next
tick. Archived bases still hold their documents and vectors, so they count
wherever bases are counted.

### Narrowing a search { #narrowing-a-search }

`POST /rag/search` and the agent's retrieval tool take a `filters` object beside the
query. Four dimensions, all stamped onto every chunk at ingest:

| Field | Is |
|---|---|
| `source` | Where the document came from — the upload, a sync connector — from a fixed vocabulary |
| `document_type` | The parsed filetype, derived at ingest rather than supplied |
| `organizational_unit` | The one author-supplied, corpus-dependent dimension |
| `date_from` / `date_to` | An inclusive range over the document's own date |

**OR within a field, AND across them.** `source: ["upload", "google_drive"]` matches
either; adding `document_type: ["pdf"]` narrows to PDFs among those two. A chunk that
carries no value for a dimension being filtered on **fails closed** — it is excluded
rather than admitted, so a filter never widens what the query already reached. An
empty list is refused with 422 rather than read as "match everything", which is the
same refusal-over-silence rule the rest of this page follows.

**A filter cannot reach another tenant.** The tenant restriction is built from the
caller's own resolved collection, never from the request body — there is no field in
which to name one — and it is ANDed into the query before the top-k is computed, so a
selective filter cannot surface a row from outside the scope. An app-scoped,
deployment-wide collection is matched on *having no tenant stamped* rather than on an
equality every organization would fail, which is what lets everybody read the shared
base without anybody reading each other's.

**A filter cannot reach another knowledge base of the same name either.** The tenant
alone does not tell every pair apart: an app-scoped base and a personal base outside
any organization both have none, and an organization's base and a member's personal
base in it both have the organization. So every chunk also records the knowledge base
it was ingested for, and search, the vector count, the replace lookup and delete read
a base's own chunks only; deleting a document also removes its own chunks that
record no base. A chunk written before chunks recorded their base, and not filed
by the upgrade, matches by its tenant as before - except for a personal base
outside any organization, whose search and count take none of those
([#2537](https://github.com/vstorm-co/agenticos/issues/2537)).

Deleting a knowledge base whose collection name another base still holds keeps the
shared table, and the cleanup job queued with the delete removes the chunks filed under
the deleted base. An organization purge and an account deletion do the same for the
bases they remove, and so does dropping a collection (`DELETE /rag/collections/{name}`),
which also deletes only that base's document rows; for a kept default it removes
only the chunks of the documents it deleted, so an upload made after the drop keeps
its own, and a chunk with no document row stays
([#2560](https://github.com/vstorm-co/agenticos/issues/2560)).

Deleting a knowledge base (`DELETE /kb/{id}`) while another base holds its name also
deletes the unfiled document rows of its organization, with their files and chunks,
unless another base of that organization holds the name and still lists them - the
same rule as a collection drop ([#2560](https://github.com/vstorm-co/agenticos/issues/2560)). Otherwise unfiled chunks stay, matched by
their tenant, and unfiled document rows stay listed under the bases of their tenant
([#2537](https://github.com/vstorm-co/agenticos/issues/2537)).

When no other base holds the name, both routes and `rag-drop` delete the same rows,
with their files: the base's own rows and the unfiled rows of its tenant. That is its
organization's for an organization's or a personal base, the ones with no organization
(what `rag-ingest` writes) for an app-scoped base, and none for a personal base
outside an organization.

Both routes then keep the table if it holds an unfiled chunk the base does not take:
an operator's `rag-ingest` or CLI sync into the held name, or another tenant's. A
claim cannot refuse content that arrives after it, and the caller has no authority
over it. Only the chunks the base takes are purged, and the other rows under the name
stay as they are.

Unless the base is a default, which stays on the name, the name is left as `rag-ingest`
leaves it: no base holds it, `rag-drop <name>` removes it, and `claim` refuses it to
everyone but an app admin and an organization whose chunks are all that remain
([#2747](https://github.com/vstorm-co/agenticos/issues/2747)).

A chunk write with no base holds the name until it commits, so the table is asked only
after any such write already running has finished. A write that reaches the name while
it is reserved is refused, and the file has to be ingested again. The cleanup job drops
only a reserved name, so a rerun of the job leaves a write made after its first drop.

A large document can hold the name for several seconds. A create on the name
(`POST /kb`, `POST /rag/collections/{name}`) waits for one second and then answers
409 with a request to try again, because each waiting request occupies a database
connection and enough of them refuse every other request. A delete waits for the
write to finish.

A personal base outside an organization takes no unfiled chunk, though a chunk its own
rows name goes with it. A legacy chunk with no base, no organization and no tracking
row has unknown ownership. It keeps the table but is **not readable through an
app-scoped base**, even after an app admin claims the name ([#2773](https://github.com/vstorm-co/agenticos/issues/2773)).

An app-scoped base takes global unfiled chunks and tracking rows only when their
`writer_kind` is `operator`. New `rag-ingest` and CLI sync writes record that origin;
platform ingestions record `document`, which survives deletion of a user or base.
Migration `0300_unfiled_writer_provenance.py` treats old origin tags as untrusted,
retains certain document ownership and quarantines everything ambiguous as
`legacy_unknown`. Organization-scoped unfiled reads retain their tenant restriction.

**Upgrade action:** audit a retained collection from the server shell. The command
uses the database only and prints aggregate counts, never document content:

```bash
uv run agenticos cmd rag-unfiled-provenance <name>
```

Only after inspecting the source and confirming that its unknown global unfiled data
is an operator import intended for every organization, run:

```bash
uv run agenticos cmd rag-unfiled-provenance <name> --confirm-operator
```

This requires an interactive confirmation (`--yes` supplies it for automation).
The update is atomic and repeatable, and skips chunks or rows with known document
ownership. Keep uncertain data quarantined; re-ingest it into its authorized base,
or use the existing operator `rag-drop <name>` procedure when it should be removed.
Claiming the name in the console never confirms its data's origin.

Otherwise, and always for `rag-drop`, the cleanup job drops the table. Another
tenant's unfiled rows under the name stay, with their files, because the caller has no
authority over them. Nothing stands behind them once the table is gone, so they are
marked as failed: that tenant's next base on the name lists them as failed, an
uploaded document has to be uploaded again, and a sync indexes a synced document
again.

Before, `DELETE /kb/{id}` left the tenant's unfiled rows behind the dropped table,
still listed as indexed, and the collection drop deleted every row under the name,
whichever tenant it belonged to ([#2568](https://github.com/vstorm-co/agenticos/issues/2568)).

An upload or a sync still indexing a file for the base when it is deleted leaves
no chunks behind. The write takes a lock on the base's row that conflicts with the
delete's, in the transaction that inserts the chunks: a write that comes second finds the base gone, writes
nothing and fails at the index step, and a write that comes first commits before
the delete, whose cleanup then removes its chunks
([#2561](https://github.com/vstorm-co/agenticos/issues/2561)).

A single document deleted while it is still indexing leaves no chunks behind
either. Its row has no vector document id until the ingest records one, so the
delete may have nothing to remove; the worker that finds the row gone when it
records the result queues a job, in the same transaction, that removes the
chunks it has just written and is retried if the removal fails. A delete that discovers the newly recorded id queues the same durable removal
from the id its deleted row holds
([#2565](https://github.com/vstorm-co/agenticos/issues/2565)).

A local sync queued for a base deleted before it runs ends with an error and writes
nothing
([#2561](https://github.com/vstorm-co/agenticos/issues/2561)).

An agent searches the knowledge bases it is bound to under their own scopes, not by
resolving their names again. An agent bound to two bases that share a name
searches their combined scope, excluding other same-named bases.

An agent binds only bases of its own organization: the organization's bases
and personal bases made in it. Publish refuses an app-scoped base, and a
personal base its owner made in another organization. The knowledge base list
still shows the owner those, because the owner may read them. The agent's
collection picker and a specialist's do not offer them. One an agent already
lists stays ticked and marked so it can be removed. A workflow's Knowledge
search step reads every base the caller may read and still offers them all.

A personal base keeps the organization it was made in, and embeds on that
organization's key. Once its owner leaves that organization they can still read
it, but they cannot upload to it or delete from it, and nothing embeds on it any
more: a queued upload or a sync into it stops without a key.

**`GET /rag/collections/{name}/filter-values`** answers with the `organizational_unit`
values actually present in the collection, under that same scope. It exists because
that dimension is whatever the authors wrote: guessing a value returns silently empty,
which reads as "nothing on this subject" rather than "no such unit".

### Editions of one document { #editions-of-one-document }

A knowledge base often keeps every edition of a document, each as a file of its own. Which files belong together, and in which order, is stored: a file name cannot decide it, because people save `doc_1` and then `doc_1_final`. Someone with write access to the base groups the files, gives each a label and a place, and names the document.

- A group holds files of one base, whatever they are called, and a file is in one group at most. A file filed under no base cannot be grouped.
- Files may share a place, such as a PDF and a DOCX or two languages. All of them are searched, except **duplicates**: a file marked `is_duplicate` repeats another at its place and is searched only if no other there can be. The same file added twice needs no mark, only its later copy is searched.
- The **current** edition is the last one in the order that has searchable text. Until a new file is indexed, the one before it stays current.
- A group with one file left stays. A document that is broken up lets its files go, and a name pattern does not group them again.

**A search reads the current edition only.** The older editions of a grouped document are left out in the query itself, before the best passages are picked, so they take no place in the results. This holds for the agent's tool, `POST /rag/search` and a workflow's Knowledge search step alike. A file in no group is always searched, so a base without groups answers as it did before.

The current edition is chosen before the other filters: a date range that only an older edition falls in finds nothing, not outdated text. `filters.parent_doc_id` names one stored document and reads it, whichever edition it is. The operator's `rag-search` command reads every edition.

**`document` and `edition` search one document.** The agent's tool, `POST /rag/search` and the Knowledge search step take both. `document` is a document's name, a file's name or part of either; case, spaces, `-` and `_` do not matter. Alone it reads the current edition, and `edition` picks another by its label. A name that fits several documents or none is never guessed at: the API answers 400 with the names that work in `details.names`. `document` cannot be combined with `filters.parent_doc_id`.

`older_editions` in the response names the documents among the results whose older editions were left out, at most five with ten editions each. Each result has its own `older_editions` too, with the `document` and `editions` to ask for next. A search returns up to 50 passages (`limit`), as many as an agent can be set up for.

`GET /kb/{id}/editions` lists the documents with their files, and the indexed files nobody has decided about. **Nothing is saved without a preview**: `POST /kb/{id}/editions/preview` shows which files are searched before and after, with notes on what looks odd, and returns a `preview_token`. `POST /kb/{id}/editions` takes the same change with that token within 30 minutes. If a file or document in the preview has changed since, it answers 409 with the code `GROUPING_CHANGED`. Files that arrived since then do not block the save.

**A new copy keeps the place of the one it replaces.** That is a file synced again from the same address, or an upload with `replace` under the same file name. A file renamed at its source keeps its place where the source has stable ids, such as Google Drive and Dropbox. On S3 and in a local folder a renamed file is a new file, in no group until somebody adds it. So is an upload without `replace`.

A solution bundle carries the groups with the documents of the base. Each save is recorded in the audit log.

**In the console** these are **versions**, on a knowledge base's **Documents** tab. Select files and choose **These are versions of one document**, or open a file's menu and choose **Add to a document**. The newest version is on top. Move files up or down and check the labels. Tick two or more to choose **Mark as duplicates** or **Same version, search both**. Every edit is checked by itself, and then **Save** is on. The table shows each file's version, whether it is the current one, and of which document. The filter above it shows only current versions, only older ones or files that are not grouped. **Edit versions** and **Not a version of this document** in a file's menu correct a grouping. A file that is a version of nothing can still be grouped by hand later.

On the **Search** tab, a result says how many older versions its document has. Pick one to ask the same question there: this is the search an agent makes with `document` and `edition`. **Passages** sets how many results come back, 5 at first as for an agent.

**Switch it off for a base** with **Document versions** in its settings, or `editions_enabled` on `PATCH /kb/{id}`. It is on by default. Off, a search reads every file, no pattern groups anything, and the controls are hidden. The groups are kept and count again once it is on. Files that arrived meanwhile are not grouped by themselves.

#### Group by a name pattern { #group-by-a-name-pattern }

Someone who knows how a base's files are named can let name patterns do the grouping. The preview and save are the same two calls, with all of the base's `patterns` in the body, at most 20. A file is read by the first pattern it fits:

```json
{"patterns": [
  {"template": "{name} rev {version}", "order": "letters", "automatic": true},
  {"kind": "regex", "template": "(?P<name>.+) v(?P<version>[\\d.]+).*", "order": "numbers"}
]}
```

| Part | Meaning |
|---|---|
| `{name}`, `{number}` | Which document it is. At least one is required; `{number}` is digits |
| `{any}` | Any text, which can differ between editions |
| `{version}` | Required. `order` says what it is: `letters` (Z before AA), `numbers` (1.9 before 1.10) or `dates` (2026, 2026-03, 2026-03-31, 31.03.2026) |
| Everything else | Matched as written, in any case. The file's ending is ignored |

For names that a simple pattern cannot describe, set `kind` to `regex` (**Regular expression** in the console, where simple patterns are called **Preset**). Name the groups `name` or `number`, and `version`. The expression has to match the whole file name without its ending, in any case, and `version` has to be of the kind `order` says. An expression that takes too long, or repeats its parts too often, is refused.

The preview adds every indexed file that fits and that nobody has decided about. What a person changes or takes out there is saved as their decision, and **a pattern never changes what a person decided**. Changing or removing patterns leaves the documents they made. Two patterns never share a document.

With `automatic` on, each new file that fits is grouped once it is indexed. It joins the document that has a file of the same name or number, or starts one. An older edition that arrives late goes to its place in the order and does not become current.

A file **waits for a decision**, and is searched meanwhile, when its name does not fit, when two documents match, when its document's name is taken, or when its place is unclear. That is the case after a file such as "B final", or in an order somebody changed.

!!! warning "Leave it off for folders that outsiders can write to"

    A file whose name fits becomes the current edition as soon as it is indexed. Each automatic placement is in the audit log with the files that stopped being searched, and can be undone in one step.

A file the pattern placed is placed again when it is renamed in a source with stable ids, or let go when the new name no longer fits. A solution bundle carries the groups but not the patterns.

### Where the organizational unit comes from { #where-the-organizational-unit-comes-from }

Two writers, and nothing else sets it. A **sync source** carries a default that every
document it brings in inherits — a shared folder is a department's, and nobody labels a
thousand synced files one at a time. An **upload** names one for that file, in the
multipart body beside `ingestion`, and it is recorded on the document's own row rather
than passed to the worker, so a run queued before the field existed still binds. The
console offers both: a field on the sync wizard's last step, and one in *How the next
uploads are read and filed*, which applies to every file added until it is cleared.

It is free text on purpose. The vocabulary is whatever a deployment's corpus turns out
to use, and `filter-values` reports what a collection actually holds — a closed list
would have to be maintained before the first document could be filed under anything. A
blank is not a value: it is recorded as *no unit*, so the facet never offers one named
`""`.

**Nothing is backfilled.** A document ingested before its source or its uploader named
a unit carries none, and no rule can decide which unit it should have belonged to. Such
a document is excluded by any filter on the dimension — chunks fail closed — until it
is re-ingested. Until [#1777](https://github.com/vstorm-co/agenticos/issues/1777)
nothing wrote the field at all, so the filter matched nothing and `filter-values`
answered with an empty list for every collection in every deployment.

!!! warning "The old `filter` string is deprecated"

    `POST /rag/search` used to take a `filter` string, of which only
    `parent_doc_id == "<id>"` was ever honoured — every other clause was dropped
    without a word. It now accepts that one expression and **refuses anything else
    with 400** rather than ignoring it. Use `filters` instead; supplying both the
    string and `filters.parent_doc_id` is a conflict, also 400.

### Document tracking


Ingested documents are tracked in the SQL database via the `RAGDocument` model:

| Field | Description |
|-------|-------------|
| `collection_name` | Target collection |
| `filename` | Original filename |
| `filesize` | File size in bytes |
| `filetype` | File extension (without dot) |
| `status` | `processing`, `done`, or `error` — the `DocumentStatus` members, and the only three values the column holds. A collection's *indexed* count filters on `done`; it filtered on a fourth value nothing has ever written until [#148](https://github.com/vstorm-co/agenticos/issues/148), so every knowledge base reported `indexed_count: 0` however many documents had finished |
| `error_message` | What failed, if `status` is `error` — see below |
| `vector_document_id` | ID in the vector store |
| `chunk_count` | Number of chunks created. Recorded since [#147](https://github.com/vstorm-co/agenticos/issues/147); a document ingested before it holds `0` and its collection's card under-reports until it is re-ingested |
| `storage_path` | Path to original file (for re-ingestion/download) |
| `organizational_unit` | Which part of the organization this document belongs to — from the upload, or inherited from the sync source. `null` for a document nobody filed |
| `created_at` | Ingestion start time |
| `completed_at` | Ingestion completion time |

**A replacement retires the row it replaced.** Every ingest path — the upload,
the CLI, a sync run — writes a *new* tracking row, while an ingest with
`replace=true` deletes the vector document it supersedes and inserts one. So the
older row is left describing vectors nobody holds: its `chunk_count` keeps being
summed into the collection's totals, and its parsed-content view has nothing to
read. Completing an ingest therefore deletes the tracking rows pointing at the
vector document it replaced, along with their stored copies of the file. Without
that a directory synced nightly reported a collection growing by its own size
every night.

**A synced document keeps no original, and says so.** The upload path stores a
copy under `rag/{collection}` and a sync does not: a synced file's bytes live in
the system it came from, and mirroring every one of them onto this deployment's
disk to make one button work is a cost per corpus rather than per failure. So
`storage_path` is empty for these and `has_file` is false, which is what a
surface offering a download has to read. **Re-running the sync is the retry** —
since [#990](https://github.com/vstorm-co/agenticos/issues/990) it skips
everything unchanged and re-fetches exactly what has no document, so retrying
four failures out of forty costs four transfers rather than forty.

**Every path opens the row before the file is indexed.**

Written afterwards, a row whose write failed — a database blip, a name longer than
the column — left the vector document stored and untracked. The next `new_only` run
then matched its hash and *skipped* the file before reaching the write, so it stayed
searchable, invisible and undeletable for good.

This order's worst case is a row that says `processing` beside a document that
finished, which is visible and can be deleted.

The connector sync stopped writing afterwards in
[#992](https://github.com/vstorm-co/agenticos/issues/992), and the local-directory
one in [#997](https://github.com/vstorm-co/agenticos/issues/997) — which also gave a
locally-synced file that fails to parse a row and a reason. It had neither, so a
sync log saying four of forty failed named none of them.

**A synced row says which file it tracks**, in `source_path`: `gdrive://<id>`,
`s3://bucket/key`, or an absolute path for a local or CLI sync. That is what
retires a previous attempt at the *same file* — a failed parse writes no vectors,
so `complete_ingestion`'s retirement has nothing to match and both rows used to
survive, one more per failure, each counting toward the collection's
`document_count` ([#996](https://github.com/vstorm-co/agenticos/issues/996)).

**An upload stores no address**, and so retires nothing. Its only name is a
basename, which is not an address: two people can upload different `report.pdf`s
and, with `replace=false`, mean both to exist. Retiring by that name would delete
the first one's failed row — its diagnosis, its retry and its stored file — for a
caller who asked for no such thing. A `NULL` address matches no comparison, which
is the answer wanted rather than one to work around, and it is what every row
written before the column has.

Four things decide what a retirement may take, and each of them was got wrong
first:

- **By address, never by filename.** That is the collision
  [#990](https://github.com/vstorm-co/agenticos/issues/990) removed on the vector
  side reached from the other direction: `a/readme.md` and `b/readme.md` in one
  bucket share a basename, so a name match deletes the other file's row.
- **In the new row's scope, never by collection name.** A name is not unique, so
  two organizations, or two bases of one, can sync the same path into it. A row
  filed under a base retires only the rows that base lists — its own and its
  tenant's unfiled ones — and an unfiled row only the unfiled rows of its own
  organization ([#2747](https://github.com/vstorm-co/agenticos/issues/2747)).
- **`ERROR`, not "has no vector id".** Those are different sets, and treating
  them as one is a race: a `PROCESSING` row belongs to an attempt still running,
  and two overlapping ingestions of one source would have the second delete the
  first's live row — after which the first finishes, replaces the vectors and
  finds no row to complete.
- **A failed *supersede* is not a failed ingest.** `ingest_file` inserts the new
  document before deleting the one it replaces, so a delete that raises used to
  return an error while the vectors were sitting there — an `ERROR` row with no
  vector id, which the next attempt would retire and orphan them. The insert
  having succeeded is the whole answer: the lingering old document is logged, and
  a duplicate somebody can see and delete is not a failure to report.

The connector sync wrote no row at all until
[#992](https://github.com/vstorm-co/agenticos/issues/992) — the sentence above
was true of the upload, the CLI and the *local* sync only. A document from a
Drive folder was searchable and invisible: absent from the knowledge base's
Documents tab (`GET /kb/{kb_id}/documents` reads `get_for_kb`), absent from the
collection's own `document_count`, unreachable by delete, and a failure was a
number in the sync log with no per-file reason anywhere.

Failed ingestions can be retried via `POST /rag/documents/{id}/retry`. It
re-reads `storage_path` — the copy the upload kept for exactly this — and
dispatches the parse again, replacing whatever the failed attempt indexed. A
document that did not fail, or that has no stored file — one that predates
uploads keeping theirs, or one a sync ingested — is refused with a 400 rather
than moved to `processing`
([#441](https://github.com/vstorm-co/agenticos/issues/441)).

A collection's own settings are under **Edit** in its page header: the name,
the embedding provider, key and address (the model stays as created, and a move
is tested first), and how documents are parsed. Who can search it is shown but
fixed; **Share** gives people and groups access. **Upload with different
settings…**, on the **Upload** button's menu, sets changes for the next uploads
only and leaves the collection as it is. A deployment admin creating a collection
also sees **Every organization (deployment-wide)**: an app-scoped collection,
which may name only deployment-wide connections and keyless providers.

In the console, a failed document has a retry icon beside **Failed** for anyone
who may edit the collection. A retry parses with the collection's settings as
they are when you click it, and records them on the document. So a scan that failed
with OCR off is retried after turning OCR on, without uploading it again. A retry
is refused when the current parser no longer reads the file's format, and the
document keeps its settings. A retry replaces only what its own failed attempt
left; another upload of the same file stays in the list.

The changes pending for the next uploads (**Upload with different settings…** on the **Upload** button's menu, then **Apply**) apply
to a retry too, in place of the ones the file was uploaded with. With none
pending - after **Revert** - a retry reads with the collection's settings alone.

Through the API, `POST /rag/documents/{id}/retry` with no body keeps the
changes the file was uploaded with; a body's `ingestion_override` replaces them,
and an empty one means the collection's settings alone. A retry never replaces
another upload of the same file, even when the original upload asked to replace:
upload the file again with `replace=true` for that. **Revert** in the banner drops the pending
changes.

The retry also refuses an organization's document filed under no knowledge base: its
chunks would be written deployment-wide, where the organization's base that lists it
does not read, so it has to be uploaded again. One with no organization is an
app-scoped base's, which reads there, and is retried
([#2568](https://github.com/vstorm-co/agenticos/issues/2568)).

### What a failed ingest says

`error_message` is a stored column, rendered on the documents page and in a
source's sync history to everyone who can see the collection. So it carries a
summary rather than whatever the client that failed happened to say:

```
The document could not be indexed (AuthenticationError) - check the
collection's embedding credential, then retry the upload. The worker log has
the full error.
```

Three parts, and each is there for a reason. **The stage** — parsing, indexing,
recording the outcome, or a whole sync — is the one thing the reader cannot
work out afterwards, and it separates a file this collection's parser does not
read from a credential the provider refused. **The exception's type** is kept
because a class name is a symbol: it says the credential was refused or the
upstream timed out without naming the host that said so. **The advice** is what
the reader can actually do.

One failure is reported by up to three handlers — the stage that raised, the
check that a returned failure is not `done`, and the flow's backstop — and the
**first** one to record it keeps the row, because it is the innermost and the
most specific. A retry clears the message, so the next attempt records its own.

A refusal this platform raised itself is passed through whole instead, because
its message is written here and is the most useful thing to show: *"No embedding
credential is configured for this collection"*, *"Organization monthly budget
exhausted: $40.15 spent of $40.00 limit"*.

What is **not** stored is the failing client's own text. A provider SDK, `httpx`,
`boto3` and the Google Drive client all put the request they were making into their
exception message, which routinely means an endpoint, an internal host, a bucket, or
a URL with a key in its query string — and unlike an HTTP error body, a column is
read again weeks later by anyone who opens the failed document.

That text is not lost: every one of these call sites logs it with
`logger.exception`, so the worker log has the message and the traceback, and a job
that re-raises has its type, message and last frames on its row in
`background_jobs`, where only the deployment's owner reads them.
`app/services/rag/failures.py` is where the column and the log are separated.

The log is a smaller audience than the column, not a safe one — treat a worker
log as something only operators read, and see [#440] for why the redaction
filter this deployment ships does not currently scrub it.

[#440]: https://github.com/vstorm-co/agenticos/issues/440


### Sync operations

Sync operations are tracked via the `SyncLog` model, recording source, mode,
total files, ingested/updated/skipped/failed counts, and timing. View sync
history via `GET /rag/sync/logs`.

**Which stored document a file corresponds to is one question, and an indexed one.**

`IngestionService.existing_document` hands it to the store's
`find_existing_document`, which looks the document up one metadata key at a time —
`source_path`, then a `filename` the document has not addressed under a different
path, then `content_hash` — in that precedence, stopping at the first hit.

It answers with both the document's id **and** its stored `content_hash`, and the
two come back together on purpose: they are facts about *one* document. Computed by
separate lookups with different rules they could disagree, so a sync compared a live
file's hash against a different document's and either re-embedded an unchanged file
every night or skipped a changed one as current
([#548](https://github.com/vstorm-co/agenticos/issues/548)).

`PgVectorStore` serves each lookup from a **hash** index on that metadata key. Hash
rather than btree, because the lookups are equality-only and a `source_path` is
unbounded — a btree would fail its row-size limit and take ingestion down with it.

The indexes are built with the runtime table and backfilled onto older collections by
migration `0058_backfill_rag_lookup_indexes`. That makes the check a handful of
indexed statements, rather than the read of the whole `rag_<collection>` table into
worker memory it used to be — once per ingested document, on a collection that could
hold hundreds of thousands of chunks
([#1102](https://github.com/vstorm-co/agenticos/issues/1102), the ingest half of
[#27](https://github.com/vstorm-co/agenticos/issues/27); its other half paginated the
tracked-documents listing).

A base-class fallback still answers by reading the listing, for a store that has no
index to lean on.

`new_only` skips a file whose stored hash matches, `update_only` skips one that
is unchanged and ignores one that is new, and `full` replaces whatever it
matches. A store that cannot answer the listing is treated as "no match" rather
than as a match: a failed query is not evidence that a document is absent, but
acting on it as though a document *were* present would delete one.

**Both flows, and they have to agree.** One `sync_mode` column feeds a local
directory and a connector alike, so a mode meaning one thing for each is the defect
whatever either does alone.

A connector sync implemented none of it until
[#990](https://github.com/vstorm-co/agenticos/issues/990). `sync_mode` reached only
`ingest_file`'s `replace` argument, and `ingest_file` never skips — so on the default
`new_only` the previous document was neither found nor deleted and a **second copy**
was inserted every run.

A week of nightly syncs was seven copies of every chunk, ranked against each other in
every search and each one paid for in embeddings. The `skipped` counter beside it was
initialised and never incremented, which is a sync log truthfully reporting
`skipped=0` every night.

Where the decision is taken differs between them, because a remote file's bytes
cost something to fetch. `update_only` needs no bytes to skip a file it has never
seen, so that answer is given before the download; a hash needs them, so an
unchanged file is recognised after one and before the embedding, which is the
expensive half. A connector that reports a revision which follows content, as
Dropbox's content hash does, lets a later run skip an unchanged file before the
download as well.

A stored document carrying no `content_hash` is re-ingested
rather than assumed current: skipping a file that may have changed is the answer
nothing later corrects. A file that was replaced is counted as an **update**
rather than an ingestion, read off `replaced_document_id` rather than off the
result's own sentence.

**Two things about matching, both of which decide whether a document survives.**

`existing_document`'s last-but-one resort is a *filename* match, and it exists so a
file uploaded through the browser and later synced from the folder it came from is
replaced rather than duplicated — an upload stores its filename as its `source_path`,
so the two agree and it stays reachable by name.

A document naming a **different** address is not a candidate for it. A bucket holding
`a/readme.md` beside `b/readme.md` had the second key find the first's document by
name, so equal contents skipped it and unequal contents replaced the first — either
way a first sync could not keep both, and said nothing.

The same collision applied to two local files of one name in different directories.

And a replacement **inserts before it deletes**. `insert_document` is where the
embeddings are computed, so a provider that refused between the two statements
used to leave the collection holding neither document — permanently, because a
failed ingest is returned rather than raised and nothing retries it. Both for the
length of an insert is a state a search survives; neither is not.

One source's history is `GET /kb/{kb_id}/sync-sources/{source_id}/logs`.
The source must belong to that base, otherwise the route returns **404**.
Each recorded run keeps its original base and organization as its access boundary:
reassigning a source does not grant the new base access to earlier private runs.
Filtering happens before the page limit. Legacy runs without a recorded base
remain attributable through their source.
Deleting a recorded base archives the historical source link before the base ID is cleared, so that history cannot become visible through a reassigned source.

Reconciliation, unchanged-document claims and vector tracking use the target
base's document scope. Reassigning a source clears its cached sync state and last
status; completion of a run admitted for the old target cannot restore them.

### What a sync source is not allowed to decide

!!! danger "Whoever can drop a file in a shared folder chooses the string the next sync handles"

    Two of those strings used to be taken at face value: a file name that was a
    path (`../../../../home/app/.ssh/authorized_keys` is a legal Drive name), and
    a folder id that reached Drive's query language. `remote_names.py` refuses
    both, and `BaseSyncConnector` - not a connector - decides where a byte lands,
    so a connector added later inherits the refusal rather than having to
    remember it.

A source's contents are not the deployment's to trust, and on a Drive folder
shared outside the organization they are not even the tenant's: sharing is what
folder sharing is *for*.

!!! danger "A file name is a label, not a path component"

    `../../../../home/app/.ssh/authorized_keys` is a legal Drive file name, and the
    connector wrote `dest_dir / file.name` verbatim — outside the temporary directory
    the worker had made, wherever its uid could write, and then ingested from there.

The name is now reduced to its final component, and the result *resolved and
confirmed* to be a child of the sync directory. So `..`, its encodings, its
lookalikes, and a symlink already sitting in the directory are **one question**
rather than a list of spellings to keep up with.

A name that is no component at all — `..`, `.`, `/` — is refused. Anything else lands
inside as one file.

**The destination is `BaseSyncConnector`'s answer, not a connector's.** An
implementation is handed a path and writes to it (`_fetch`), which is what makes a
connector added later inherit the refusal rather than have to remember it.

**A folder id reaches a query language.** The Drive query wraps a parent id in
single quotes, so `x' in parents or name contains 'salary` is a well-formed,
wider query. A folder id is now checked against what Google can issue — letters,
digits, `-` and `_` — where the query is built, which is the one funnel both the
configured folder and every sub-folder id pass through. `validate_config`
asks the same question, so a hostile value is answered by the route that
accepted it rather than by a sync log an hour later.

**A Google Drive source runs on its own credential or not at all.** The
connector used to fall back to `GOOGLE_DRIVE_CREDENTIALS_FILE` whenever
`service_account_json` was absent, which meant a tenant's folder id chose what
was listed under the *operator's* service account and whatever that account had
been shared. The fallback is gone; the setting now serves only the
`rag-sync-gdrive` CLI command, which an operator runs from their own shell.

### The credential is a vault secret, not a config field

!!! danger "A credential never goes in a connector's `CONFIG_MODEL`"

    `sync_sources.config` says how to *find* the documents. What authenticates is
    a vault secret the source names in `secret_id` - and there is no
    deployment-wide fallback, because a fallback means one tenant's folder id
    choosing what is read under the operator's identity.

What the source names in `secret_id` is a `gcp_service_account` for Drive, an
`aws_credentials` pair for S3 or a `git_token` for a Git repository, declared by
the connector as `SECRET_KIND` and offered to the wizard as `secret_kind` on the
connector listing.

It used to be in `config`, encrypted by `app/core/crypto.py` — one
deployment-wide Fernet key over every tenant's credential, which is the weakness
the vault exists to remove, and the one place `CLAUDE.md`'s "there is no second
mechanism" was untrue. That module is gone
([#937](https://github.com/vstorm-co/agenticos/issues/937)). Three things follow:

- **A credential is added once and referenced.** Five knowledge bases fed from one
  Drive folder used to mean the same JSON pasted five times, rotated five times and
  revoked in five places. Cloning an integration now copies the reference.
- **The wizard offers what the organization holds**, filtered to the kind the
  connector needs, and links to the Vault when there is none — `InlineSecret` is
  not used here because it handles `api_key` only, and a service account is a
  multi-field form whose honest place is the Vault.
- **The service refuses a config carrying a credential.** Posting the old field
  names is answered with "a credential does not go in a source's configuration",
  rather than being dropped so the source stores and then cannot authenticate.

Reading it happens where there is a session and a tenant: the worker unseals the
secret for the source's own organization and hands it to the connector beside the
config. A connector cannot reach the vault itself, and a source whose secret was
deleted syncs no further — the connectors have no deployment-wide fallback and
must not grow one.

### Who ends up able to read what a source ingested

**The collection is the permission boundary, and a source's reach is its
credential's permissions narrowed by its own configuration.** A sync source
ingests into exactly one collection, access is decided at the collection (see
[Who may reach a collection](#who-may-reach-a-collection)), and there is no
per-document isolation inside one — so **everything that source reads becomes
readable by everyone who can read that collection.**

The two halves of that reach are not equally reliable, which is the part worth
knowing.

A Drive source is bounded by its `folder_id` and an S3 source by its `bucket` and
`prefix`, so a broad credential pointed at one folder ingests one folder.

But `config` is a field on the row, editable by anyone holding `collections:edit` on
that collection.

!!! warning "Configuration narrows the reach and cannot be relied on to keep it narrow"

    The credential's own permissions are a ceiling nothing in this product can raise.

    A Confluence token good for the whole instance, on a source somebody later
    repoints at a wider space, publishes the whole instance to every member holding
    `collections:view`. The same token scoped to one space cannot, whatever the
    config says.

That is a decision somebody has to make, and the platform's answer is to make it
**explicit rather than clever**. The alternative — mirroring each source's own
ACLs into the store and filtering at retrieval — is not on the roadmap, and the
reasons are worth stating so it is not proposed again as an obvious win:

- **There is no identity map.** A SharePoint ACL names Entra principals, a
  Confluence one names Atlassian accounts, and neither is an `organization_members`
  row. Guessing the correspondence by email address is how a platform grants the
  wrong person access to the right document.
- **An ACL is a moving target.** A permission changed in the source is invisible
  here until the next sync, so a mirrored ACL is *stale authorization* — worse
  than none, because it looks like an answer.
- **A crawler has no ACL at all**, and a git repository's is the hosting
  platform's rather than the document's. A model that only works for two of the
  candidate connectors is not the model.

So the rule for whoever creates a source, and the thing a wizard step has to
say: **scope the credential, not just the config.** A service account shared into
one folder, an Entra app consented to one site rather than a tenant, a Dropbox
app with App folder access, a Confluence token limited to a space — that is the half of the reach an edit to
the source cannot widen. Pointing a broad credential at a `personal` collection
narrows the readers but not what was ingested; a narrow credential on an `org`
collection is the shape to aim for.

**Who decided it is recorded.** Creating, cloning, repointing and deleting a
source each write an audit entry - `sync_source.created`, `.updated`,
`.deleted` - naming the actor, the connector, the collection and the *id* of the
secret, never the config document. An update that moves the source to a
different collection also records the one it left, because a rename and a change
of audience are otherwise the same entry. A clone is recorded as a creation
naming the row it came from: it points a credential somebody already scoped at a
different collection, so its audience changes while nothing about the credential
does (#983).

**And it is said before the fact, not only after it.**

The wizard's last step — the one that decides the collection — names the credential
and the audience *together*, because the pair is the decision:

> *"&lt;credential&gt; can read whatever it has been granted, and everything it
> ingests becomes searchable in &lt;collection&gt; by …"*

A connector that authenticates with nothing has no credential to name, and the
sentence does not invent one. Nor does it name one whose reader holds no
`secrets:view`.

Each scope ends that sentence differently — `personal` is its owner, `org` is
everyone who can view the collection, `app` is anybody in the deployment — and an
integration filed under no knowledge base says that nothing can search it yet.

The sentence does not wait for the collection *picker*, which only appears where
there is more than one collection to choose from. The case this was filed from is a
knowledge base offering exactly one, where there is nothing to pick and the
consequence is the same (#982).

Cloning says it too, and for the reason above: it is the only way to change a
source's audience from this product's own UI. Repointing an existing one is a
`PATCH` on `collection_name` to `/rag/sync/sources/{id}`. The source editor on a
knowledge base's **Sync** tab does not send one, and that base's own
`PATCH /kb/{kb_id}/sync-sources/{source_id}` refuses a `collection_name` naming
another base - so repointing is reachable through the API and the CLI, where the
audit entry above is what records it.

### What a new connector owes

A connector is `list_files` + `_fetch` + a `CONFIG_MODEL`, and the API calls are
the cheap part. `CONFIG_MODEL` is a Pydantic model of the config fields; the
listing publishes its `model_json_schema()` as `config_schema`, so the wizard
draws the form with `SchemaForm` - the same shape a capability publishes
([#1093](https://github.com/vstorm-co/agenticos/issues/1093)).

**An object store
is less than that**: S3, Azure Blob and GCS are one connector with three clients,
so `ObjectStoreConnector` holds the listing loop, the `<scheme>://<container>/<key>`
address and the directory-marker skip, and a subclass supplies a client, a
`SCHEME`, and which `CONFIG_MODEL` field names the container - `bucket` for S3 and
GCS, `container` for Azure. `S3Connector`
is that subclass ([#988](https://github.com/vstorm-co/agenticos/issues/988)); its
two hooks are deliberately blocking, because all three SDKs are, and the shared
class runs them on a worker thread.

Three things are not cheap, and a connector without them is a bill or a surprise
rather than a feature:

- **A change signal.** The sync path compares one since
  [#990](https://github.com/vstorm-co/agenticos/issues/990), and what it compares
  is a `content_hash` of the bytes — which means it downloads a file to find out
  it was unchanged. That saves the embedding and not the transfer. A connector
  that can answer "changed?" *without* the bytes should say so in its docstring —
  a Graph `delta` token, a page's `version.number`, a commit sha, an HTTP `ETag` —
  because a signal the flow can read before the download is the difference
  between a nightly sync that costs a listing and one that costs the whole
  folder. `content_hash` is the fallback where the remote system genuinely offers
  none.
- **A credential scoped at the source.** See the section above. A connector's
  `SECRET_KIND` says what shape the credential is; nothing in the platform can
  say how wide it was issued, which is why the guidance belongs where the source
  is created.
- **A file count somebody has thought about.** Reading a collection's document
  listing is still a full scan
  ([#27](https://github.com/vstorm-co/agenticos/issues/27)), so a connector that
  brings thousands of files makes that pagination urgent rather than tidy.
- **A listing that knows whether it is whole.** A sync removes the documents its
  source brought in earlier and no longer lists, so `list_files` answers a
  `RemoteListing` whose `complete` says whether what it names is everything. A
  listing that finishes or raises is complete by construction. One that can stop
  part-way - the web crawler at its page ceiling, or past a page that timed out -
  says `complete=False`, and that run removes nothing
  ([#984](https://github.com/vstorm-co/agenticos/issues/984)). Removal is scoped
  by `rag_document_claims`, not by `source_path`: two sources can feed one
  collection and list the same document, so each source that lists a document
  claims it. A source that stops listing it drops its claim, and the document is
  removed only when no source feeding the collection still claims it
  ([#1879](https://github.com/vstorm-co/agenticos/issues/1879)).

**A sync connector is not an MCP server.** MCP is how an agent reaches a product
*live*, mid-run; a sync source is a scheduled bulk pull with change detection
whose output is chunks in pgvector. Notion-as-a-tool is an MCP server;
Notion-as-a-corpus is a connector. Several candidates are honestly both, and the
question to answer before writing one is which half is being built — see
[mcp](mcp.md).

Which connectors are being built, and in what order, is decided in
[#938](https://github.com/vstorm-co/agenticos/issues/938): a web crawler
([#984](https://github.com/vstorm-co/agenticos/issues/984), shipped as the `web`
connector - see [website setup](howto/configure-sync-sources.md#website-setup)), SharePoint and
OneDrive ([#985](https://github.com/vstorm-co/agenticos/issues/985), shipped as the
`sharepoint` connector - see [SharePoint and OneDrive
setup](howto/configure-sync-sources.md#sharepoint-and-onedrive-setup)), Confluence
([#986](https://github.com/vstorm-co/agenticos/issues/986)), a git repository's
documentation ([#987](https://github.com/vstorm-co/agenticos/issues/987)), and
then Azure Blob and GCS, whose condition is met: `S3Connector` is an
`ObjectStoreConnector` subclass, so each of those is a client and a
`CONNECTOR_TYPE` rather than a second copy of the listing loop
([#988](https://github.com/vstorm-co/agenticos/issues/988)). Dropbox, outside
that list, shipped as the `dropbox` connector - see [Dropbox
setup](howto/configure-sync-sources.md#dropbox-setup).

Notion, Slack and email archives are decided **against** for now, each for a reason recorded
there — the last two because a conversation retrieves badly and the channel
integrations already put an agent *in* Slack.

### A connector's refusal names the field it is about

`validate_config` answers a `ConfigRefusal` — a sentence, and the field that
sentence is about — or `None` when the config is acceptable. The connector names
its own `CONFIG_MODEL` field; `SyncSourceService` roots that against the document
the wizard posted (`folder_id` → `config.folder_id`) and raises it with
`refused_field`, so it reaches the browser as `details["fields"]` in the one
shape a form reads (`app/core/field_errors.py`) and the configure step marks the
input the connector rejected.

It used to answer `(bool, str | None)`, and a flag with a sentence cannot say
*which of four inputs* was wrong. The folder-id check above knew, the reader
did not: the wizard showed one line of prose under four boxes.

Naming a field is optional, and deliberately so. A connector may refuse a config
without blaming one part of it — connectivity that fails, two credentials that
do not belong to the same account — and `ConfigRefusal(message=...)` with no
field is the honest answer there. Inventing a field name would send somebody to
edit a value that was accepted. `checked_drive_folder_id` names none for the same
reason: it answers three sinks and only one of them was sent a form to mark.

### Image description

When processing documents that contain images, the system can optionally
describe images using LLM vision capabilities. Image description is a
per-collection setting: turn it on under **Read by a model** in the knowledge
base's Create or Edit dialog and pick a vision-capable model profile there. That
section is not folded away with the other parsing details, because every picture
it reads is a model call billed to the model's key; the prompt, temperature,
reasoning and minimum picture size wait under its **Model settings**.

A new knowledge base starts with **Describe images** and **Read scanned pages
(OCR)** on, because a base without them leaves a diagram's labels and a scan's
words out of the index. No model is chosen for it: no profile states that it
reads pictures, so Create waits, saying so under the picker, until one is chosen
or both switches are turned off. A knowledge base created through the API
without an ingestion configuration reads neither.

The picker is the one the agent builder uses, so a provider, a model and its key
can be defined without leaving the dialog — a deployment with no model profiles
yet is not a dead end. What it does not offer is deleting a profile: that
belongs where an organization's models are managed, and a profile that agents
use cannot be deleted at all.

PyMuPDF has no OCR of its own: with **Read scanned pages (OCR)** on, a page with
almost no text goes to the same model as a picture, so that switch sits in the
same section and asks for the model too. Describing pictures stays a separate
choice: a PyMuPDF collection can read its scans without describing its pictures.
LiteParse, Docling and LlamaParse read scans themselves, with no model. There is
no organization-wide default model: until one is chosen, saving such a
collection, and uploading, retrying or syncing into it, is refused with a
message naming the setting.

A parser extracts pictures only while image description is on. PyMuPDF takes the
pictures a page actually draws, inline images included, not every picture its
resources list - some exports list every picture of the document on every page.
LiteParse and Docling hand over the pictures they found with their own result.
Identical picture bytes are described once per document.

PyMuPDF also renders a figure a page draws out of lines and shapes, such as a wiring
diagram or a flow chart, as a picture. A line of text inside the figure that is
alone in its shape, such as a box's name, goes with the figure and leaves the text,
as do labels set side by side on one row and a label the PDF groups with them just
beside the drawing, such as a voltage named past its arrow.

A paragraph inside it, a
row of cells its lines divide, such as a title block's, and text just around it are
drawn with the figure and stay text.

A table PyMuPDF finds there is taken for the figure's lines only when curved or
slanted lines cross its cells, as a wiring diagram's terminals do; a table with a
tick or a rounded border stays a table. A table's own ruling and a frame around a
picture are not figures, and neither is a frame around a section of text, also one
split into rows the way a word processor exports a bordered box: its heading and
paragraphs stay text. A table LiteParse reads stays a table when its cells are
shaded or merged across rows.

Parts of one drawing whose areas overlap are one figure,
rendered once. A rotated page is not searched for drawn figures, and neither is a
page whose shapes and lines would take more than a million comparisons to read.

A shape drawn behind words of running text, as a web page draws a code chip or a
highlight with square or rounded corners, is the text's background and not a
figure.

#### What PyMuPDF describes for a picture

A PDF picture is often not what the page shows: a photo pasted over part of a
diagram, an arrow or a label drawn on a screenshot, a white box hiding part of it,
or a clip path cropping it. PyMuPDF decides for each picture a page draws:

| What the page does with it | What is described |
|----------------------------|-------------------|
| Nothing drawn over it | The stored picture, with its transparency applied on white. A line drawing stored as black ink and a transparency mask is no longer sent as a black box |
| Something drawn or written over it, or a clip path crops it | A render of the page over the part that shows, at the picture's own resolution, bounded like a page preview |
| Pictures overlapping one another, with the drawings on them (a screenshot with an inset zoom) | One render of them together; each member is skipped as **grouped** |
| Covered by a later picture, shown inside a picture that is rendered, placed again at the same place, or cut away entirely | Nothing: skipped as **hidden**, **folded**, **duplicate** or **clipped** |
| Body text printed over it (a background), or a group past the maximum size | The pictures one by one, as above |

A rotated page, a rotated or skewed picture, and a picture that cannot be matched
to what the page draws are described as stored. A gradient bar counts as a picture,
as PyMuPDF lists it among them. The upload preview shows each picture that is not
described on its own with its reason and the picture that describes it.

#### Where a description goes

Each description is written **where its picture sits**, as a paragraph of its own,
in a tag that names the stored picture:

```text
Getting there

<image_description id="5f0c2a8e-1b7d-4c3e-9a51-2d6f8e0b4c17">Timetable of bus 12 - departures 07:15, 07:45, 08:15 from the station</image_description>

Prices
```

The page is **chunked before the pictures are described**. Each picture first
holds its place as a marker no strategy cuts; the description then joins the chunk
that holds the marker. A chunk with pictures is therefore longer than the chunk
size by their descriptions, and the chunks a preview shows are the chunks that are
indexed. Only when several long descriptions take a chunk past twice the chunk
size is it cut again, between descriptions, so an embedding model with a short
input still reads it. A chunk that held nothing but a picture with no
description is dropped.

The tag is one line: the model's answer is collapsed, `&`, `<` and `>` are
escaped, invisible format characters are dropped, and it is cut with `…` after
the collection's chunk size, so a chunk holds its text and up to as much again of
description. The preview shows up to 4,000 characters of it. A picture drawn twice is described in both places for one model
call. A chunk's `image_count` is the number of descriptions in that chunk.
Documents indexed before this change keep their `[Image: …]` lines until they are
indexed again.

| Parser | How the place is found |
|--------|------------------------|
| PyMuPDF | From the page's geometry, in both output formats: before the first text below the picture's top in its own column, headers and footers and text drawn on the picture aside, else after the last text above it. A picture whose column holds no text keeps PyMuPDF's own order, and a drawn figure there goes last. A picture inside a table goes right after the table. |
| LiteParse, `markdown` | From LiteParse's picture references (`![](img_p1_1.png)`). A reference inside a paragraph, a table row or a code block puts the description after that block. No reference reaches a chunk, with description on or off. |
| LiteParse, `text` | From LiteParse's figure blocks mapped onto the lines it wrote. On a page with several columns the description goes after the column band, and a page that cannot be mapped gets its descriptions at the end. |
| Docling | From the pictures that come inline with Docling's result. |
| Vision model, Markdown server | Not described by the collection's model: these parsers hand back Markdown and no pictures. A vision model writes what a picture shows into the page itself (the built-in prompt asks for one sentence in square brackets). |

Known limits, each from the engine's own output: LiteParse breaks a paragraph
where a figure's top edge falls, in both formats, so a description can land
between two halves of a sentence; LiteParse does not extract pictures nested in a
form object; its picture bytes are resampled to the size the page draws them.
Docling crops pictures at 144 dpi, can merge pictures that touch, and gives a
picture in a Word document no page position (it is placed on page 1). Docling did
not detect pictures that a PDF only places as plain images in our tests.

Docling sends pictures inside its result, so a collection that describes pictures
transfers and holds more: about 90 MB for a 40-page document with 30 pictures. The
worker refuses a result larger than `DOCLING_MAX_RESULT_MB` (default 256) and
names the setting; see [Configuration](configuration.md).

A picture can carry two things its document says about it. A **link** drawn over
it, at least half of the link's area on the picture, as a web page links a
thumbnail to its full-size file, is written on the tag as `link="https://…"` by the
[link rule](#links-in-indexed-text), when it is at most 300 characters: the tag is
embedded whole, so a longer one is left out. A page whose pictures and links would take
more than a million comparisons to match gives no picture a link.

A tagged PDF's **alternative text** for a figure (`/Alt`, at most 500 characters)
is sent to the model with the picture as the author's description, which may be
wrong; the model's answer is still the description. PyMuPDF matches the alt text
to the picture by place, LiteParse by order when a page has as many tagged figures
as pictures and they stand in one column or one row; pictures side by side in
several rows get none, as the tree's order could match them either way.

A PyMuPDF page whose pictures and tagged figures would take more than a million comparisons
to match gives no picture its alt text.

A description is kept for the picture and its alt text together, so
the same picture under other alt text is described again.

#### When a picture cannot be described

| What went wrong | What happens |
|-----------------|--------------|
| The provider was briefly unavailable: a timeout, a rate limit, a server error (after its own retries) | The picture is sent again, up to three attempts, a few seconds apart. If all three fail it gets no description; the others are still described |
| The model rejected this picture | It gets no description and is not sent again; the others are still described |
| The model answered with nothing | That picture gets no description and is not counted as failed |
| The model cannot be used at all: a rejected key, a model that does not exist or does not accept images, a used-up quota | The document fails with that reason and is **not** retried. A sync stops at the first such document and its log names the cause. A model that is not found or does not accept images is named as such, so choose one that reads images |
| A budget refusal or an error of the platform's own | The document fails, as any other failure |

A finished document whose pictures were not all described shows **Pictures not
described: 2 of 6** under its status on the knowledge base page, and the documents
API returns `ingestion_warnings.image_description` with `failed` and `total`. A picture the parser found but could not extract also counts as missing.

If you can edit the document and its original is stored, choose **Retry missing
descriptions** under the warning, or call `POST /rag/documents/{id}/retry-pictures`.
The worker reads the original with its saved settings and reuses the descriptions
it has. A changed set of pictures or insufficient cached descriptions can stop
the retry. If more pictures are described, the worker reindexes the document
and updates the count. Otherwise the previous index and warning stay in place.
Model and embedding charges may apply.

#### Minimum and maximum picture size

`image_description.prompt` is what the model is asked about each picture. The
built-in prompt asks for everything the picture shows, small details included: its
kind, all its text word for word, every value of a chart or table with its label
and unit, how a diagram's parts connect, and what a photo shows. It asks for the
most important first, in plain sentences, within 4,000 characters, because the
description is indexed as one line cut at the chunk size.

`image_description.min_image_area_percent` (default `0.5`, from `0` to `100`) skips
pictures drawn smaller than that share of their page before they are described:
bullets, icons and rules. `0` describes everything.

`image_description.max_image_area_percent` (default `90`, from `0` to `100`) skips
pictures drawn over more than that share of their page: a full-page background or a
scanned page behind its own text costs a model call and repeats what the page
already says. A page with no text of its own keeps such a picture, because it is all
the page says: an export that is one image per page, or a scan read with OCR off.
`100` describes every picture.

Both apply to PyMuPDF, LiteParse and Docling, which all report where a picture sits;
the console shows a page with familiar pictures marked described or skipped at the
chosen values, and the upload preview lists the skipped ones as too small or too
large.

#### Kept descriptions and pictures

Pictures are described **one after another**, and each description is saved the
moment the model gives it. A document that fails later, or is retried or
reindexed, describes only the pictures still missing. An answer is filed under
the picture's bytes, the model, the endpoint serving it and the prompt and model
settings, so changing any of them describes the pictures afresh. Failures are never cached.
When some pictures fail, the cache also marks successful empty answers so that
a retry skips those pictures. An OCR failure during a retry keeps the previous index.

Each described picture is also stored, in the deployment's file storage, under
the id its tag carries. The knowledge capability's `view_picture` tool opens a
picture by that id: the model sees the picture and the chat shows it with its
document and page. An agent opens only pictures of documents its own search can
reach. The document viewer shows the stored picture beside its description.
An answer can show a picture in its text as `![caption](picture:<id>)`; it is
served at `/api/v1/rag/pictures/<id>` to anyone who can read its knowledge base.

Descriptions and pictures belong to their document and are deleted with it, its
knowledge base or its organization. A sync opens a new document on every run, so
synced documents describe their pictures again. A copy `view_picture` showed in
a conversation is that conversation's own and stays with it.

## From a channel

A file sent to a Slack, Teams, Telegram or Mattermost bot enters here, not beside here.
The adapter fetches it with the bot's own credential, it goes through the same
validation a browser upload does, and it becomes the same `ChatFile` row — so the
routing above applies unchanged and a channel cannot become the lenient path.

What differs is only what a refusal looks like: there is no form to show an error
in, so a file that was too large or of an unsupported type is named in the bot's
reply. See [Channels](channels.md#files).

## Recap

- An upload answers **202** and is indexed in the worker, handed over with
  `spawn_after_commit` so the row is durable before anything looks for it.
- Parsing and byte I/O run on a **dedicated bounded pool**, never the shared
  executor that also carries password hashing.
- **One table per collection**, created at runtime, owned by nothing in Alembic —
  and the name has to be free, because the vector namespace is deployment-global.
- Each worker flow builds and **disposes its own engine**. A connection error
  part-way through a large batch is this shape.
- **A credential is a ceiling; configuration is not.** Binding a broad token to a
  collection publishes whatever it can reach to everyone who can view the
  collection.
