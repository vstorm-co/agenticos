# Apps { #artifacts }

An **app** is a page you or an agent can publish, such as a weekly report,
a dashboard or a presentation. Readers can bookmark one link and open it
again after you publish the next version. You decide [who can open it](#who-can-open-it).

## Create and edit an app { #create-and-edit-an-app }

In **Apps → New app**, choose **Document**, **Slides** or **HTML**. You need
a member account with `artifacts:create` to create an app. You own the new app.
It starts private, with a working draft and no published version.

You can also start from existing content.

- On a published app, **Edit draft** opens the working copy for everyone with
  edit access. **Use as template** creates a separate private draft from the
  published source you can read. Comments, grants, live queries and actions
  stay with the original.
- In chat, adjust an allocation or select an offer and choose **… → Save to Apps**.
  This saves your choice as a private Markdown draft. Moving a slider or
  selecting an offer doesn't send your choice to the agent.

Only editors can see the draft, who else is editing and the **Edit history**.
The editor saves automatically and can merge changes to separate parts of
the source. If changes overlap or someone publishes a newer version, the
editor stops the conflicting save. Use **Save a copy** to keep your work
in a private draft before reloading. The history keeps up to 50 saves,
with a 16 MiB limit that can shorten the list.
Select a save in the history to compare it with the previous one.

One organization can keep draft history for up to 10,000 Apps. The saved
revisions share 1 GiB, including those in unpublished Apps. A save that exceeds
either limit leaves the previous history unchanged.

Wait for **Saved**, review the draft and confirm **Publish changes**.
If the draft changes in the meantime, publication stops. Readers see the
previous version until you publish and any required [data consent](#consent-the-owner-decides-who-reads-the-data)
is in place. Publishing preserves the audience. To change it, use **Share**.
A public link pinned to an earlier version still opens that version.

### Documents and slides { #documents-and-slides }

**Preview** and **Edit** at the top switch between reading and changing the app.
This keeps the current slide and leaves the published version unchanged.

**Document** stores Markdown. Format headings, lists, quotations and text in
the visual editor, or edit the source. **Insert a visual** copies a recent
[visual](#visuals) into the document. Everyone who can open the published
document can see that copy. Updating the original leaves the copy unchanged.

**DOCX** imports everything a Word document shows as text at the selection:
paragraphs, tables, list numbers, footnotes, form ticks, equations, the figures of
charts, and each header and footer once. Headings, lists, bold, italics and links to
web and e-mail addresses are kept. Reviewers' comments stay out.

The export has editable paragraphs, lists, links and tables. Imports accept files up to 10 MiB.
Check the formatting after conversion. Page layout and embedded media don't carry
over: a picture leaves its description, or `[Image]`, in its place, and Word gets a
caption for each visual.

**Slides** opens a 16:9 canvas. Add, duplicate or reorder slides, then move
and resize text boxes, PNG or JPEG images and single-series charts. A deck
can have up to 50 slides, 50 objects per slide and 300 objects in total.
Each chart holds up to 24 points. Use images under 3 MB and up to 16 megapixels.
The [app size limit](#supported-formats) includes the embedded images.

Select an object on the slide or in **Layers**. Change the font, size, colour,
alignment and emphasis of text. Edit chart labels and values, then choose a
column, bar, line or area chart. You can also add a rectangle, ellipse, arrow
or line.

Under **Presentation files**, review the number of skipped objects before
confirming a PPTX import. It replaces the slides in the draft. **Export PPTX**
creates editable PowerPoint objects. You can edit all four chart types. Fonts
and layout can change. Keep the original file if you need unsupported objects.

**Download HTML template** saves the editable deck with its player. If you ask
an agent to adapt it, have it change only the `agenticos-slides` JSON and
keep the player intact. Other HTML pages, including custom browser decks,
have no PPTX export.

In the **HTML** editor, click an element in the page. The bar beside it changes the
font size and colour. **Edit text** opens a panel with the text of the whole card or
row, so a title, a price and a button are edited together. The panel offers three
sizes and the page's own colours. Press the chosen size again to return to the size
the page sets.

To describe a change instead, select **Ask** with the name of the agent that made the
app. The agent's proposal opens beside the element. **Use it** puts it into the draft.

Select a slide by number when its HTML uses `data-slide` or the `slide` class. Use
**Source** for nested markup, stylesheets or scripts. The draft preview blocks App
scripts and remote requests. Test interactions on a private published version. DOCX
and PPTX conversion requires `artifacts:view`.

DOCX and PPTX share a limit of 6 imports per member and 30 per organization
each minute. Exports have separate limits with the same counts. Each API worker
accepts one active export per organization and at most two across organizations.
If an export is busy, wait for the time in the 429 response's `Retry-After` header.
Send the JSON body within 30 seconds. Its limit is twice the App size limit
plus 1 KiB for JSON, up to 10 MiB plus 1 KiB.

Apps reject archives with more than 1,024 parts,
over 24 MiB of expanded content or excessive compression. Deployment limits
can be lower.

Choose **Insert file** (paperclip) in a document, slide or HTML page. Pick a file or
drop it in the dialog. Select **Preview**, **File card** or **Link**. You can change
the display later. Adjust width in a document or page, or move and resize the object
on a slide. A PDF shows its first page and a link to the original.

Supported files include PDF, PNG, JPEG, GIF, WebP, MP4, WebM, MP3, M4A, Ogg, Opus and
WAV. Playback depends on your browser. The limit is 100 MiB per file or the
deployment upload limit if lower. Each App can store 500 MiB including covers.
Across all Apps, one organization can store up to 5 GiB and 10,000 files.
Upload requests are limited to six per member and thirty per organization per minute.
PDF previews count toward the byte limits.

Each organization has two separate attachment download limits per minute.
Members can download 512 MiB and public links can serve another 512 MiB.
The server reserves the requested range up front. If a download stops early,
it returns the unused part to the same limit for that minute.
Each API worker serves up to 16 simultaneous downloads. A single
organization can use 10 slots. A draft editor or a signed viewing token can
use six. Public links share 10 slots across the worker and eight per organization.
The API returns 429 with `Retry-After` when a limit is reached.

Versions share the same files. Removing a block leaves earlier versions intact and
does not free storage. **Use as template** copies each file in the published
source once. When you save a private copy after an editing conflict, the copy
includes the files referenced by your working draft. These files and their PDF
previews count toward the new App's and the organization's storage limits.
DOCX and PPTX exports use the file name as a caption.

### Table values in a draft { #table-values-in-a-draft }

To include a figure from [Virtual Tables](virtual-tables.md), choose **Link data**
and select a table, record and column. The reference looks like
`{{table:<tableUUID>:<recordUUID>:<columnUUID>}}`. In a document, insert it
in plain Markdown text. For slides, copy the reference and paste it into a
text box or use it as a numeric chart value.

You can use up to 20 distinct references in a draft. Choose a cell with a
single value of up to 2,000 characters. References don't work in URLs, code,
embedded visuals or arbitrary HTML.

Each editor loads the values with their own table permissions. **Freeze values**
replaces the references in the draft with the displayed values, so all editors
can read them.

The editor checks linked cells every 10 seconds. If a reference can't be
resolved, fix it or remove it before publishing. The confirmation shows
the exact values that will be published. If you keep the references in
the draft, you can publish again when the figures change.

!!! warning "Check the audience before publishing"

    Confirming publication includes the values you see in the published
    version. Anyone who can open that version can read them, even without
    table access. A subsequent change in the table leaves that version
    unchanged. For a dashboard that refreshes as readers open it, use
    [live data](#live-data), which has separate owner consent rules.

### Comments and suggestions { #comments-and-suggestions }

In **Share**, choose access for a member or group. Direct and group grants
combine with the member's role. A public link carries no discussion access.

| Access | What it allows |
|---|---|
| **View** | Open the published page without comments. |
| **Comment** | Also read the discussion, start a thread, reply, mention someone and suggest changes. |
| **Edit** | Also edit drafts, review suggestions and publish. |

Select text in the editor or on a published page, then choose **Add a comment**.
The field opens with the selection attached. Open threads highlight matching
text in the preview when the passage occurs once. The author's avatar stands beside
it and opens the thread there. Each comment and reply shows how long ago it was
written. Hover over the time for the exact date and time zone.

Press **Enter** to post a comment or reply. **Shift+Enter** starts a new line.
When the `@` menu is open, use the arrow keys to select a person or agent.
**Enter** or **Tab** inserts the name. **Esc** closes the menu.

The editor opens with comments collapsed unless you follow a thread link. Select an
avatar beside the text to open its thread, or **Comments** to see them all. The back
arrow returns to the list or the chat you came from.

Comments stay with their published version. **Editors only** keeps notes in
the working copy across publications. Mentions notify only people who can see
the discussion. The thread author with comment access or an editor can resolve
and reopen a thread independently of the suggested change.

Select text and type `@` in a new comment. Choose an agent you can run,
describe the change and select **Ask an agent**. The instruction and selection
appear in the thread and go to the agent. Review the result privately and
choose **Share suggestion** for each proposal you want others to see. In the editor,
**Use it** shares the proposal and accepts it at once.

An editor accepts or rejects each suggestion separately. Acceptance changes
only the draft and requires exactly one match for the original text in the
current source. If the selection has changed or occurs more than once, make
the edit manually. Use the source editor for HTML markup.

## Shared-page attribution { #shared-page-attribution }

Public app viewers show a floating badge with the AgenticOS logo and a GitHub link by default. Shared conversation pages show the same badge below the conversation. An Owner or Admin can hide the footer for the whole organization in **Organization settings → Governance → AgenticOS on shared pages**. The next page load uses the current setting. Password-protected apps show the footer only after unlocking. The footer belongs to the viewer; downloaded files and embedded app content are not modified.

## App appearance { #app-appearance }

The chat preview, the full viewer and public links follow the reader's
**light** or **dark** theme. With **System** selected, they follow the device.
On a public link, use the theme button to override that preference for the
open app. Switching keeps your place in the document
and leaves the console theme and saved versions unchanged.

Markdown reports and the bundled HTML templates support both modes. Custom
HTML can respond to `prefers-color-scheme`. Fixed colors stay as written.

The page still owns contrast. In the bundled page styles, `--ao-muted` is a
background color; secondary text uses `--ao-muted-fg` or the `.ao-muted` class.
Using the background token as text can make it unreadable in either mode.

## Publish from an agent { #publishing-one }

Enable the **Apps** capability for your agent. It can publish
(`publish_artifact`), find (`list_artifacts`), read (`read_artifact`) and
preview (`preview_artifact`) published pages. It can also request sharing
(`share_artifact`) or export a PDF to its [workspace](sandbox.md)
(`export_artifact`). These tools work with published versions. An agent
can publish directly while you have a draft open.

The page comes from one of three places:

- **A file in the agent's workspace**, ending in `.html` or `.md`. This is the
  usual case for an agent with the [Sandbox](reference/capabilities.md#files-shell)
  capability: it writes `report.html`, runs whatever builds it, then publishes
  the file. The bytes are read through the run's own workspace backend, so it
  works on every sandbox backend.
- **The page passed inline**, for an agent without a workspace or a short page.
- **Edits to the page already published** under that name - see below.

The chat shows a card for the published page. The card links to the version
*this* run published, so reading the conversation later still shows what was
published in it, not what the page shows today.

### Changing part of a page

Changing a word should not cost the whole page again. The agent calls
`read_artifact` with the page's name, which returns the current version as it
was written, then `publish_artifact` with the same name and `edits`: exact
replacements, applied in order. Each one must match exactly one place in the
page; a miss or an ambiguous match is sent back to the model to fix. The result
is a new version like any other.

The edits carry the version they were made against. If another run published in
between, nothing is written and the model is told to read the page again, so an
edited copy of an older page never replaces a newer one. Reading follows the
same rule as opening the page in the console: the person the run acts for must
be allowed to open it. A page over 100,000 characters is returned cut, and says
so; an edit can still name text past the cut.

### Finding a page again

Each message is a new run, and a run sees the earlier turns as text only, so the
model does not keep the names it published under. `list_artifacts` lists the
agent's pages in the run's environment, newest first and at most 50: each with
its name, title, current version, format, live bindings, visibility, whether a
public link is on, when it was published, its console link, and `may_edit` -
whether publishing under that name from this run updates the page rather than
being refused. The model checks it before choosing a new name.

The list is read as the person the run is for, by the console's rule: their own
pages, the organization's and those shared with them, or every page for a role
that sees every page. In a group chat the channel sees only organization-wide
pages: never the speaker's private or team pages, nor a page shared with the
speaker alone. A surface with nobody signed in, such as a public widget, lists
nothing.

## Live data

A page can show records from [Virtual Tables](virtual-tables.md) that stay
current, instead of the copy it was published with. The agent passes `bindings` to
`publish_artifact`: each binding is a name and a **page query** - a table, the
fields the page reads from it, and optionally filters, a sort and a limit. The
page calls `agenticos.onData(render)`, and `render(data)` runs with the first
data and again on every refresh. `agenticos.data` is a Promise of the first data.

```js
agenticos.onData((data) => {
  // data.tickets = { status, records, fields, count, truncated, limit }
});
```

Each binding arrives as `status` (`ok` or `unavailable`), `records`
(`{id, <field>: value}`), `fields` (label, type, options and state for each),
`count`, `truncated` and `limit`. A page that gets no reply within 10 seconds
sees every binding `unavailable`; a listener added after that asks once more.

**Everyone who opens a live page reads the same records**, whatever their own
access to the tables. The query is read with the access of the page's
[owner](#who-owns-a-page), and only once the owner has agreed to share it
([consent](#consent-the-owner-decides-who-reads-the-data)). So a page is for
data everyone who can open it may see. The records are read when somebody views
the page, and are never stored in it.

### What a binding freezes

A page query is not a link to a saved view. The agent names a `table`, or a
[saved view](virtual-tables.md#saved-views) by id or exact name, and the platform
**copies** the view's filters and sort into the page when it publishes. Editing
or deleting the view later changes nothing on the page.

| In the binding | Meaning |
|---|---|
| `table` or `view` | The table to read, or a view whose filters and sort are copied. Not both |
| `fields` | Each name the page reads, mapped to a column by id or label |
| `filters` | `{column, op, value}`, all of which must hold; added to the view's filters |
| `sort` | `{by, direction}`; replaces the view's sort |
| `limit` | At most 1,000, which is also the default; replaces the view's |

A view's `visible_columns` and `group_by` are ignored: the binding's `fields`
decide the columns. A filter may name a column the page does not read, and the
owner is told which. There is no free-text search on a page query, so a view that
has a search **cannot be bound**; the publish is refused and names it. A view
whose filter names a column that is gone is refused the same way.

Formulas, lookups, rollups and link labels are allowed. They read more than the
column the page names, so the query records everything it reaches: a formula's
input columns, a lookup's or rollup's link and target, each linked table, and
the column each linked table labels its records by. The agent's spec must grant
read on the table, and the person behind the run must read every table the query
reaches, because nobody can bind what they cannot read.

The publish result describes each query in words - its table, filters, order,
limit, and each field with what it reads (`Status (single_select)`, `Pay band:
formula over Salary, Level`). It is the text the owner agrees to, so the agent
checks it is what it meant. A binding carried forward unchanged says `kept`.

A binding name is lower-case letters, digits and `_`. A field name may be written
as its column is labelled: words of letters in any case, digits and `_`, with single
spaces between them, such as `Status` or `Created At`. Both are at most 64
characters, and `__proto__`, `constructor` and `prototype` are reserved for both
(`id` too, for a field). A page has at most 5 bindings, and a binding at most 50
fields.

Version 3 of the [page kit](#the-library-set) draws a binding for the agent:
`AO.records("#tickets", data.tickets)` inside `agenticos.onData` renders the
records as a table with a head from the fields' labels, numbers and dates
right-aligned, choices as badges and every value written as text. Before the
data it shows a loading line, and an `unavailable` or empty binding and a cut list
each get their own message. `AO.onData` in version 3 is
the same call as `agenticos.onData`. A bound page whose script never asks for
its data still publishes, with a [warning](#the-page-contract-and-the-publish-warnings).

### A workflow's log as live data { #a-workflows-log }

A binding can also read the log of a [workflow](workflows.md) - the lines its steps'
Quick Logs wrote - to build a dashboard on a page that stays current. Give the binding
`"kind": "workflow_log"` (a binding with no `kind` reads a table, as every binding
published before this did). It is a second kind of page query and follows the same
rules: it is resolved when the page is published, frozen, read with the access of the
page's [owner](#who-owns-a-page) and only after
[consent](#consent-the-owner-decides-who-reads-the-data).

| In the binding | Meaning |
|---|---|
| `workflow` | The workflow's id or exact name. It must be one the agent's Workflows capability binds, as for an [action](#actions), and the person behind the run must be able to view it - and so must the page's owner when the publish changes the binding |
| `step` | Optional: only this step's lines, by the step's id, its label, or - for a step with no label - its kind's name, such as `Send email`, when that is unambiguous. It must be in the live version or the draft. A step with no Quick Log is allowed, and the publish result notes that it will read no lines |
| `outcomes` | Optional: only lines that left by one of these - a port, or `error`. Any of them matches, and a line that left by several ports, stored as `a, b`, counts as each |
| `run` | Optional: a run id, or the 4 or more characters it starts with |
| `include_test` | Lines written by test runs as well. Off by default |
| `lines` | Serve the newest N lines, newest first. Up to 500 in one binding; the log's own route pages 100 at a time |
| `per_day` with `days` and `tz` | Serve the count of lines per day and outcome instead: `days` is 7, 30 or 90, today included, and `tz` an IANA name (UTC by default) whose days are counted |

Give `lines` or `per_day`, not both. These are the filters and limits of
`GET /workflows/{id}/logs` and `GET /workflows/{id}/logs/summary`, served by the same
code. The workflow and the step are resolved to ids when the page is published and stored
with the filters: renaming the workflow or the step later changes nothing on the page.
An unknown workflow, one the agent does not bind or the person cannot view (all said the
same way, so a refusal never confirms it exists), an unknown step, a filter that does not hold or a limit over 500
refuses the publish, and the message says which.

The page receives it through the same `agenticos.onData` call. With `lines`, a binding
arrives as `status`, `records` (each `{id, created_at, step, outcome, status, message, run_id}`), `count`, `truncated` and `limit`, cut by the page's record and byte limits like
a table's. With `per_day` it arrives as `status`, `days` (every day of the window, oldest
first, each `{day, counts: {outcome: n}}`), `total`, `window_days` and `tz`, with no
record limit.

```js
agenticos.onData((data) => {
  const week = data.errors_per_day;
  if (week.status !== "ok") return;
  AO.chart("#errors", {
    type: "bar",
    data: {
      labels: week.days.map((d) => d.day),
      datasets: [{ label: "Errors", data: week.days.map((d) => d.counts.error ?? 0) }],
    },
  });
});
```

published with `bindings: {"errors_per_day": {"kind": "workflow_log", "workflow": "Order intake", "outcomes": ["error"], "per_day": true, "days": 30, "tz": "Europe/Warsaw"}}`.

The publish result and the owner's consent say it in words: which workflow, which
filters, and whether it serves the newest N lines or counts per day over D days.

Any
change to a log binding - the workflow, the step, the outcomes, the run, test lines, lines
or per-day, the limit, the days or the time zone - changes the page's queries, so it needs
the owner's consent again, and a [data change review](#consent-the-owner-decides-who-reads-the-data)
marks it as showing more.

A log has no columns, so it cannot drift; instead the binding is
`unavailable` when the owner can no longer view the workflow (`creator_lost_access`) or the
step is no longer in it (`source_changed`, naming `step`). Two limits are different from a
table's: a page that reads a log **cannot have a public link**: publishing a log binding is
refused while the link is on, the link cannot be turned on or pinned to a version that
reads a log, and such a version cannot be restored while the link is on. A log binding is
never served on a public page.

The roles that read every table also read a page's log without consent only when they
view every workflow, which every built-in role that reads every table does; one that does
not waits for the owner's consent like an editor.

### Who sees what

Which version a viewer is served, and whether its data is read for them, depends
on who they are.

| Viewer | Served | Its data |
|---|---|---|
| The page's owner | The latest version | Always |
| Owner, Admin, Builder and Operator, even view-only | The latest version | Always, for the roles that read every table (`tables:view` at ALL) |
| Anyone else who can edit the page | The latest version, so an editor's agent keeps editing what is current | While the owner's consent to that version holds |
| Everyone else who can open it (the **audience**) | The newest version that was ever consented to, or that reads no data | While the owner's consent to it holds |

The audience is never served a version nobody agreed to share. When the data's
consent no longer holds - an editor withdrew it, or the owner changed - the
audience still gets that **whole page**, and every binding arrives `unavailable`
with the reason `awaiting_consent`; the page says "The data appears once
the page's owner confirms it." When no version at all is consented or free of
data, the audience sees "This page isn't available yet" and nothing else.

A binding is also `unavailable` when what it reads changed since the page was
published. The reason is told only to someone who can edit the page; a reader
sees how many sources are unavailable.

| Reason | What happened |
|---|---|
| `creator_gone` | The page's owner is no longer an active member |
| `creator_lost_access` | The owner can no longer read a table the query reaches, or view the workflow whose log it reads |
| `source_changed` | A workflow-log binding's step is no longer in the workflow (`step` is named), or a column's meaning changed (its type, a formula, a link or lookup target, an aggregate, an archived or restored option), or a column or table was archived, or a linked table now labels its records by another column. The column's current label is named |
| `awaiting_consent` | The owner has not confirmed sharing this version's data, or it was withdrawn |
| `public_link` | A workflow-log binding was asked for on a public page, which never serves one |

One binding going `unavailable` leaves the others working. The page is never
blocked from a table change: nothing stops a column from being changed, and the
binding stops serving until the agent publishes the page again, which resolves the
query against the table as it is now. Renaming a column does not change a binding;
the page keeps reading it by the name the agent gave. Adding an option to a select,
or relabelling one, does not either.

### Consent: the owner decides who reads the data

A page's data is read with its owner's access, so the owner decides who else
reads it, per version. That decision is **consent**: the owner reviews the page
queries in words - each query's table, filters, order, limit and fields, every
linked table it reaches, and who will read it - and confirms.

The review names who will see the page: the roles that see every page (Owner,
Admin, Builder and Operator), the page's visibility, the people it is shared with
and the groups, including future members. The owner can only
confirm what they read themselves.

A version's data is in one of these states:

| State | Meaning |
|---|---|
| `not_needed` | The version has no bindings |
| `pending` | Nobody has confirmed it. The audience keeps the version it had |
| `consented` | The owner confirmed it, or it was consented to automatically |
| `declined` | A request to confirm it was declined |
| `withdrawn` | A consent that no longer holds: an editor took it back, or its owner is no longer the page's owner |

A new version is consented **automatically** when its page queries - and
everything they reach - are the ones the owner already consented to. Otherwise it
is `pending`: that includes the first bound version, unless the owner has
[auto-consent](#auto-consent) on.

The owner, and the owner alone as themselves, confirms in the viewer. While the
latest version waits, the strip under the page's title says so, with **Confirm data**:
it opens what the version shares and with whom, and the confirmation carries a
fingerprint of exactly what was shown. If the page was republished in between, or its
queries moved, the confirmation is refused and the owner looks again. Confirming
also checks that the owner can still read every table the query reaches.

An Owner or Admin may confirm for the owner. It is audited as consented by them
for the owner, and the owner's access still backs the data. Anyone with an `edit`
grant cannot: a grant to edit the page is no authority over whose data it reads.

**Withdrawing** takes the consent back. Anyone who can edit the page, as
themselves, uses **Stop sharing data** in the viewer's menu. Every consent given
so far is void, not only the latest, and auto-consent turns off. Every
`edit_data` grant on the page drops to `edit` as well, so a data editor's next
republish waits for the owner instead of undoing the withdrawal. The audience
keeps the page and loses its data until the owner confirms again. Withdrawing
only narrows who reads, which is why every editor may do it.

When the owner leaves the organization, their consents lapse with their
membership. An owner who is removed and invited again starts fresh. An owner who
is deactivated and reactivated revives their consents: reactivating is an
account-wide act, in every organization the account belongs to.

Owning a page lends nothing once the membership ends. A run acting for an owner
who has left or been deactivated no longer lists, opens or changes their pages,
and they stop receiving the page's notifications.

#### Republishing

When an editor other than the owner publishes a version that reads different
data, the version is `pending` and the platform files a **version request**
for the owner - see [Share requests](#share-requests). Until the owner decides,
the audience still sees the earlier version. The publish result says "The audience
still sees v2 until Alex confirms this version's data in the console." (with the
owner's name, or "the page's owner").

A run with no person behind it can republish a bound page only unchanged - the same
bytes and the same queries, which needs no person and no consent. It cannot swap
the code that receives the owner's records. A publish by an editor is refused when
the page's owner cannot read a table the query reaches.

#### Auto-consent

The owner can switch on **Share new versions automatically** for a page. It is
off by default and only the owner, as themselves, turns it on, never an agent. It
asks first: "Any data change your runs make to this page, including new tables and
columns, reaches everyone who can open it without asking you. This includes API runs."
The audit entry records the confirmed text.

It covers only the owner's own republishes. An editor's republish still waits.
Auto-consents are recorded as automatic, and when one reaches more than the version
served before it, the owner's strip lists it: "v4 was shared automatically and
shows more data: +Deals, +Salary". The owner or an Owner or Admin turns it off, and
withdrawing or handing the page to someone else turns it off too.

It never covers a run that started while an administrator impersonated the owner,
however late that run publishes: a background run, a workflow step or a run resumed
after an approval carries it with it, and the same holds for an editor's data-editor
grant (below). Republishing queries the owner already confirmed is still consented.

#### Data editors

The sharing menu offers View, Comment and Edit. Existing `edit_data` grants still
allow a person or group to change data queries on republication. Choosing Edit does
not grant that additional consent.

A republish by someone with `edit_data` is consented automatically, recorded as made
through their grant. They still have to read every table the query reaches, and the
owner still has to. The role scope of Owner or Admin never implies it. Anyone who can
edit the page lowers or removes it, and an ownership switch drops every
`edit_data` grant to `edit`.

### Who owns a page

The first owner is the member who created the draft or the person the
first publishing run acted for. The owner's permissions apply to live
queries, and the owner consents to sharing the results. Ownership never
changes automatically. If you delete the owner, the page has no owner.

The owner hands it to another active member of the organization with **Change
owner** in the viewer's menu, and an Owner or Admin may reassign any page, one
whose owner is gone included. Each does it as themselves, not by impersonating
someone. A grant to edit the page does not allow it. There is no agent tool for it.

The switch is immediate, with no acceptance step. The page's data stops reaching
the audience until the new owner confirms it, every consent so far is void for good
(so handing the page back never revives an old one), auto-consent turns off, any
pending request is voided, every `edit_data` grant drops to `edit`, and the old and
the new owner are notified, except whoever made the switch. It is audited as
`artifact.owner_changed`.

Giving an owner-less page visibility `private` counts as taking it over, and is open
only to an Owner or Admin. It goes through the same rules.

### Share requests

Widening who can open a page that reads data - a wider visibility, or a new
grant or a higher level - is the owner's decision, or an Owner's or Admin's for the
owner. Narrowing is open to every editor. A page that reads no data keeps the
ordinary sharing rules.

Anyone else who can edit the page and tries to widen it does not get a refusal.
The platform files a request. There are three kinds:

| Kind | Made by | Asks |
|---|---|---|
| `audience` | An editor, in the Share dialog or through their agent's `share_artifact` | To widen who opens the page |
| `access` | A member of the page's organization who opens its link without access | To open the page, with an optional note |
| `version` | The publish of another editor whose version reads different data | To confirm that version |

A member can have one pending `audience` and one pending `access` request per page,
and a page has one pending `version` request; a newer one replaces the older.
Requests are limited to ten an hour per person per organization by default
([`RATE_LIMIT_ARTIFACT_SHARE_REQUESTS_PER_HOUR`](configuration.md)). A `version`
request counts against the publisher's allowance too: past it, a republish still
replaces the pending request, but the owner is not notified again.

The page's owner decides. When it has no owner left, the
Owners and Admins can decline; to approve, they first hand the page to a member
(**Change owner**), who confirms the data. A request goes void without a decision when the page's queries change, the owner changes or the page is
archived.

The owner is notified in the console and by email, as set in **Settings →
Notifications** ("Page requests"). The notification names the page and the
requester, never its data.

They are answered in a **Requests** section of the Share dialog, and a **Requests** button in
the viewer's strip shows how many wait. Approving an `audience` or `access` request
applies the visibility and grants it asked for, each only where it still widens.
**It never consents to data**: when the version the audience is served has no consent
that holds, approving is refused with "Confirm the page's data before sharing it", and
the owner confirms the data first, then approves. Declining shares nothing.

An `audience`
or `access` request made under a membership that has since ended - the member was
removed and invited again - cannot be approved; decline it.

The list of requests (`GET /api/v1/artifacts/{id}/share-requests`) always holds every
pending request. With `include_decided=true` it adds the decided and void ones, which
are kept, newest first and a page at a time with `skip` and `limit` (50 by default, at
most 100); `total` counts all of them, and the Share dialog says when it shows only the
newest decided ones.

The requester is not told when it is decided: the page opening, or not, is the
answer. A page that reads no data takes a plain `access` request, which any
editor of it may approve.

#### Requesting access

A member of the organization who opens the link of a page they cannot open sees "You
don't have access to this page", a note field and **Request access**. Nothing else
is revealed: no title, owner or agent. A signed-out visitor or somebody from another
organization gets the ordinary not-found.

#### Reviewing a changed version

A `version` request opens the page for the owner on the pending version, with its real
data. The strip says who changed the data the version shows, with **Review data
change**. The panel compares the version's page queries with the one the audience
sees now, binding by binding and in words: fields, filters, order, limit and linked
tables added, removed or changed, each marked **Shows more**, **Shows less** or no
change, new bindings with their full disclosure, and unchanged ones collapsed.

A toggle, **What others see**, shows the page as the audience has it. The panel names
who published the version and when, and links to the conversation when the owner may
open it. **Approve** confirms the version. **Decline** keeps the audience on the earlier
version and marks the version `declined` in its history; a later republish asks again.
In the Requests list a version request offers **Review data change**, not Approve:
it is confirmed from the review.

### Sharing a page from an agent

`share_artifact(name, visibility?, people?)` lets an agent ask for a page to be
shared: `visibility` is `team` or `org`, `people` are members by full name or
email and groups by name, each asked at view level. It **never shares anything**. It
files an `audience` request for the person the run is for - the owner's own run
included - and answers "Waiting for Alex to approve in the page's Share dialog".
The approval is a person in the console, signed in as themselves, never a tool call.

A name that matches nobody, or several people, is reported back, never guessed. It
asks for nothing public: the public link is only set up in the console. A run with
no person behind it, such as a widget visitor, cannot ask.

### What the viewer sees

A page with bindings shows a **Live** badge on its card, in the dashboard's
artifact widget and in the viewer. In the viewer its dot pulses while the data
arrives and turns amber when some sources are unavailable to this viewer. A
viewer who can read none of them sees no badge, and neither does an older version.

The viewer has **Refresh**, which reads the data again and updates a page that
uses `agenticos.onData` in place, with when it was last read in the button's
tooltip. Beside it is a menu to refresh automatically: Off, every minute, every 5
or 15 minutes, or every hour. Each viewer picks their own, and the choice is
remembered per page in that browser.

Auto-refresh does nothing while the tab is hidden, and reads once when the tab
comes back if a tick was missed. It stops when the data is refused (the page is
gone for this viewer) and when no source on the page can be read, until the
viewer clicks Refresh and a read answers. A failure that says nothing about the
page, such as a server error, keeps it polling. A busy answer (429) is tried
again twice, a second apart, before the viewer is told "Busy, try again in a
moment."

A line under the strip appears only when something needs attention: a version
waiting for confirmation, a request to review, or sources that cannot be read. A
refused page says "This page's live data is not available to you." A reader whose
sources cannot be read sees how many ("2 of 3 sources unavailable to you"). An editor
also sees why for each source, with an **Open the table** link to the bound table.

When an agent publishes a new version while somebody has the current one open,
the next read (a refresh, manual or automatic) moves the viewer to the version
they are now served: the page is loaded again, with its own data. A viewer who
picked a version from the version menu stays on it.

On an older version, live data is not read. The viewer says "Live data only on the
current version." with **Open current**, and, for an editor, **Restore** for that
version. A restore resolves the version's page queries against the tables as they
are now, so it is a new query when a table moved on, and it waits for consent like
any other republish.

### How the data reaches the page

When the console opens a page it asks for a signed address that carries who the viewer
is. The content route reads each binding **once, on load**, and writes the result
into the page's platform script, so the first `onData` call already has its data
and no round trip follows. A [public link or an embed](#live-data-on-a-public-link) is
written in the same way, under stricter gates. Nothing is injected for a thumbnail, a
card or a version from the history.

Refresh and auto-refresh keep using the data route and a `postMessage` from the console,
which now answers the same page-query rows for everyone served that version. The route
is never cached, the address is short-lived, and a record's content is kept out of logs.
A binding that cannot be read in time or fails in the database is injected `unavailable`
and the page still renders.

### Limits

Every answer is bounded, so one page cannot take the deployment down:

| Limit | Value |
|---|---|
| Bindings per page | 5 |
| Records per binding | 1,000 |
| Shaped data per page | 4 MiB, split fairly between the bindings |
| One query | at most 2 s |
| One page | 5 s deadline |
| Data loads | 30 a minute per viewer, one in flight per viewer, and a cap per process |
| Reasons-only reads (`rows=false`, an editor's strip) | The same limits, counted separately from data loads |
| Share requests | 10 an hour per person per organization (audience, access and version) |

A cut binding says `truncated: true`, with `limit` set to `records` or `bytes`
and `count` as the number of records served. `bytes` also covers a read whose
measured cost ran out before the shaped data filled the page's share.

The deadline is checked before each query, without cancelling any: each query runs
at most the smaller of 2 s and the time left of the 5 s, and no query starts once
the 5 s are spent, so a page answers in about 5 s and the wall clock can reach about
7 s. Injected loads count against the 30 a minute, like refreshes. Past a rate limit
the data route answers 429, the console retries a busy answer twice, and a page served with
its data gets `busy` bindings. When Redis is down, the rate limit's floor and the
in-flight limit count per API worker, and the per-process cap still bounds each worker.

### Who may publish a bound page

A page binds to a table only if the publishing agent's spec grants read on it, and
the person behind the run reads every table the query reaches, checked when the
page is published or a version restored. Revoking either later does not stop
pages already published; the owner's access is checked again on every load.

Publishing a draft in the console rechecks the existing queries and actions.
When an agent changes a bound page, its run must act for a member. This can
be a signed-in member in chat or the HTTP API, a linked channel sender or a
schedule's creator. An unchanged republish needs no person.

A visitor to a widget, embed or hosted page, an unlinked channel sender
and an agent event delivery (GitHub, email or webhook relay) do not qualify.
The same applies throughout a chain of workflow runs started through a public
entry point.

## Copy an App { #copy-an-app }

In a project export, select the App and review its dependencies. The copy includes
the current HTML or Markdown source and its inline assets. ZIP stores the source
as a separate file. Check the source for private text before sharing the archive.
You need permission to edit the source App and the destination publishing agent.

The new App is private. Public links, sharing grants, live records and approvals
stay behind. If the source declares actions, queries or a form, the current copy
opens as a static page. Map the form to a workflow with the same Form trigger
step ID. Skipping that workflow removes the form binding from the copy.
To use the declarations, publish the mapped agent and workflows,
review the bindings in **History** and restore version 1. Restore checks access again.
Queries may need new consent.

Table queries need matching column labels and types. When you select a different table,
review the option labels too. An App with no publishing agent or a query for one
specific past run can only map to an existing App. A query that needs another linked
table requires manual setup. IDs written directly in page code remain unchanged.

If you skip a dependency, the import omits the actions and queries that use it.
A query with an archived column or option makes the App available by reference only.
A filter on a workflow step keeps its step ID.

## Actions { #actions }

A page can start a [workflow](workflows.md), or ask an existing agent for something
([an agent as an action](#agent-actions)), but only when a person agrees. The page
does not act: it asks, the console shows the person what would happen, and the run
belongs to them. This is how a page becomes a small app - a form that files a request,
a button that approves an invoice - without the page holding any power of its own.

### Declaring actions

The agent declares the workflows a page may start when it publishes, with the `actions`
argument of `publish_artifact`: up to five entries, each a workflow (its id or exact
name) and a **label**, the word the page uses for it.

```json
{"actions": [{"workflow": "Approve invoice", "label": "Approve"}]}
```

An entry may name an agent instead, with `agent`; see
[an agent as an action](#agent-actions).

A workflow can be an action only when all of these hold:

- the publishing agent has it in the [Workflows capability](reference/capabilities.md#workflows),
  so what a page may start is part of what the agent's author reviewed;
- it is live (published, not archived) and starts from a **Manual** or **API** trigger;
- the person behind the run may view and run it. One they may not is answered as if
  it were not bound, so a refusal never names a workflow the person cannot see.

The label is plain text of at most 60 characters with control and invisible characters
removed; empty, it becomes the workflow's name. Leaving `actions` out keeps the
current version's, and `[]` removes them. The publish result lists each declared
action in words, or says `kept`. A Markdown page cannot have actions. A run with
nobody behind it cannot add or change them, and can only republish unchanged a page
that already has some. Restoring an older version checks its actions again against
the agent as it is now, and is refused if one no longer stands.

Actions are stored with the version, so a new version replaces the whole list and an
older one keeps its own. Unbinding a workflow from the agent later does not edit a
published version; the workflow's own state and each viewer's access are checked every
time the page is opened and again when a run starts.

### Visitor access

Public links and embeds start in view-only mode. On a link without a password, the
App owner can open **Visitor access** and select one declared workflow they can edit
and run. Review its connections, costs and final answer before enabling execution.
Anyone with the link can start that workflow as the owner and see its final text
and structured answer. The visitor never gets a console account or a run log.

Set a limit of 1–30 starts per minute for the App and 1–168 hours of retention after
completion. File uploads and result downloads start off. For uploads, list allowed
extensions and set the limits per run (up to 10 files and 25 MB total).

Use `agenticos.chooseFiles`, `run`, `onRun` and `openFile` as in a member App. The host can
preview text and common raster images. It displays HTML as source. Only files returned
by this run are available. Download them before closing or reloading the tab, which
discards its private receipt. Expired runs and files leave on the next cleanup.

Changing link settings, rotating the link or disabling execution revokes existing
receipts. A different App or workflow version needs review. Revoking access does
not cancel work already started.

### Who sees which actions

When the console opens a page, it lists the actions the **served version** declares
that this viewer may run now: each with the workflow's real name, the page's label and
the fields its trigger asks for. One the viewer may not run is left out. The viewer's
strip has a **Workflows** menu, with links to each workflow’s runs; a page that also
runs agents calls it **Run** and links each agent's page.

A page gets no actions, and its `run` call is rejected at once, when it is shown:

- on a public link or embed without [visitor access](#visitor-access), in a preview or a thumbnail;
- as an older version from the history, or one that is not the version this viewer
  is served (an audience still waits on consent for the newer one);
- to a member who cannot run any of its workflows, or to a session that is impersonated.

The start route refuses all of the same, so a page that skipped the console would
gain nothing. A page on a public link or in an embed can still send values to the one
[form](#public-form) it declares.

### Running one from the page

In the page, `agenticos.run(action, input)` - `AO.run` in the
[page kit](#the-library-set) - asks the console to start an action. `action` is a
workflow id, the page's label or the workflow's name. The console matches the id
exactly first, then the label, then the name, ignoring case. A tier that fits two
actions matches nothing and does not fall through to the next.
`input` is an object holding exactly the values the workflow's trigger declares. The
call returns a Promise of the finished run, and `onRun` (`AO.onRun`) hears each change
on the way:

```js
AO.run("Approve", { invoice: "INV-204" }).then(
  (run) => show(run.status, run.output_text),
  (error) => show("not run", error.message),
);
```

The console starts nothing until the person has agreed. Every run, however many came
before, opens a confirmation dialog:

- its title is the **workflow's own name**, and the page's label appears only as a quote;
- it shows every value the page sends, in full and as text, with characters that draw
  nothing or reorder the text written out (`\u{202E}`);
- **Run** is disabled for half a second and never takes focus, so a click already on its
  way does not agree; Cancel has the focus;
- one question is open at a time, across run and link dialogs, and a request that arrives
  meanwhile is refused as `busy`;
- after **three declines** for one opening of the page (reloading the frame keeps the
  count) the console stops asking and refuses further requests until the page is
  opened again.

A request is refused without a dialog when it is too early (the frame has not loaded),
names an action the page does not declare, does not fit the workflow's fields, or comes
from anything but the page's own frame under the nonce the console minted for that load.
A message from another frame, or a stale page, is dropped without a reply.

The promise rejects with an `Error` whose `message` is a short code, so the page words
its own copy:

| Code | When |
|---|---|
| `cancelled` | The person declined |
| `busy` | Another question was open |
| `too_many_cancels` | Three declines; the page is not asked again until reopened |
| `not_ready` | The page asked before its frame had loaded |
| `unknown_action` | No declared action the viewer may run fits |
| `invalid_input` | A value is missing, unknown or the wrong type; `error.problems` lists `{field, kind}` only when the console found the problem, and is absent when the server answered 422 |
| `rate_limited` | Too many runs from this person, or the caller's or the organization's admission quota |
| `not_found`, `unavailable` | The action is gone, no longer startable by hand or archived, or the page cannot run actions here at all (a view-only link or embed, a preview, history, a viewer with no runnable action) |
| `failed` | The run could not be started or followed |
| `page_changed` | The page was replaced while the question was open |
| `no_task` | The input names a file, and no [task](#app-tasks) the person may continue is open |

### What the run is

The run is the **viewer's**: it starts with their permissions and counts against their
budget, as if they had run the workflow from the console. Its trigger is **App**
(`app`), and it records the page and the version the person was looking at. The page
confers nothing; the run is refused when the person could not have started it
themselves. A run that is waiting for an approval or for someone to look at it stays in
the workflow's [run history](workflows.md#running-a-workflow), and the viewer shows a line with
**Open run**.

The page is never handed the whole run. It reads a projection: the status, the answer
text, the structured answer with file references removed, the first line of an error
(at most 200 characters), and, while the run waits on someone, the path to it in the
console. A run in a [task](#app-tasks) also carries its `task_id`, the files it
delivered by name and id, never their bytes or where they are kept, and `delivering`
while they are still being saved. Only the person who started the run can read it, and only through the page
that started it.

The console reads the run with a growing delay and posts each change to the page.
A run that waits on someone is read for ten minutes of the tab being visible. After
that the page's promise settles with the last state, `paused: true` and no `finished`,
and the page hears nothing more; the line in the viewer is the way to the run. A page
that is reloaded or closed is told nothing.

### An agent as an action { #agent-actions }

An action can name an existing agent instead of a workflow, so a page hands a request
to an agent the organization already trusts:

```json
{"actions": [{"agent": "Contract reviewer", "label": "Review"}]}
```

The agent must be one of the publishing agent's [subagents](reference/capabilities.md#delegation),
which is what that agent's author reviewed, and the person behind the publishing run must
be able to run it. A viewer is offered it only when they may run it themselves; a restore
checks it again, as it does a workflow.

An agent action takes two fields: `prompt`, the request in words (required, at most
500,000 characters), and `files`, 1 to 20 ids of the open [task's](#app-tasks) current
inputs. Each file reaches the agent as the person's own chat attachment, read as
[any attachment](file-processing.md#who-reads-an-attachment) is. Files need a task.

The run is the **viewer's**: it is queued as an API run of the agent, with their
permissions, approvals and budget, and audited as `artifact.action_started` with the
agent and the run request. In a task, every agent run continues one conversation, in the
task's Project, owned by the person who ran the first; another member running the
agent in that task is refused, because the conversation is theirs. The task bar links it.

When the agent asks a question, the run waits (`awaiting_answer`). A card above the page
shows the questions, and answering there continues the **same run** through the run's
own answers route (`POST /runs/{id}/answers`). A run waiting on an approval links its
conversation, where it is approved. The card lists the files the agent presented with
`present_file`, with **Open** and **Download**: each opens where it is kept, under the
viewer's own access, and nothing is copied or made again.

The page reads the projection a workflow's run gives, plus `questions` (each question's
wording, header, choices and whether several may be picked) and `results` (each
presented file's id within the run, its name and its size), never where a file is kept.

### Working in a task { #app-tasks }

An editor can choose **Project destination** above an internal App. Select a workflow with a file input, the Project, the root folder and a layout. Optionally enter the name of a top-level text field in the workflow output. The console uses its value as one folder name. If the folder exists, choose whether to stop or create a subfolder with the UTC date and time. Simultaneous submissions get distinct names.

With no task open, choose a file in the form. Check the destination before you add it. Adding the file starts a task when the input identifies one configured workflow. The usual run confirmation still applies. Open **Results** to check delivery separately from processing. If the output name is missing or unsafe, correct it there and retry while the files are available. The same run supplies the files. Manual tasks, public links and embeds keep their existing behavior.

A run started from a page ends, and the next one remembers nothing. When the work takes
files or more than one sitting - a contract to review, a batch of invoices - the person
works in an **App task**: one piece of work through one App, with its answers, the files
it was given, its runs and what they delivered.

The bar above a page with actions names the open task. Its picker lists the most
recently active tasks, each with its status, and finds any other by name. **New task** asks for its name and
where its files are kept, and nothing is assumed:

- **In a Project.** Its files go to a folder of a Project the person may use, by
  default `<App>/<task>`: the originals to `inputs/`, what the runs deliver to
  `results/`, never over an existing file. Whoever may view the Project reads the task;
  whoever may use it continues it, each as themselves. The Project lists it on its
  [Workflow runs tab](projects.md#workflow-runs).
- **Personal.** The task keeps its files itself, and only its creator sees it.

**Results** shows the delivered files and where the task keeps them.

The task is in the address (`?task=`), so a reload or a link from the Project opens the
same one. Sharing the App or its workflow grants nothing over a task.

A task's runs are read as an agent's runs are. A run done for a task, a retry of it and
a workflow it calls are read by anyone holding `runs:view` (Builders, Operators, Admins
and Owners by default), and by whoever may view the task: anyone who may view the
Project, or for a personal task the person who started it. A member who may only view
the workflow reads none of them, nor the lines their
[Quick Logs](workflows.md#the-logs-page) wrote. The runs stay that way after the task is
deleted.

The page works with the task through the console, under the same nonce as a run, and
never holds a path, a storage key or a credential:

| Call (`AO.` in the kit) | What it does |
|---|---|
| `agenticos.onTask(fn)` | Calls `fn` with the open task, or `null` with none, now and on every change: its title, status, destination, saved answers, `can_continue`, its current inputs by field and the files its runs delivered, each by name and id |
| `agenticos.saveTask(state, {confirmed})` | Saves the page's answers (an object, at most 64 KB) against the version last read; a newer save by someone else is `conflict`, never overwritten |
| `agenticos.chooseFiles(field, {multiple})` | Asks the person for files for a `file` or `files` field the page's actions declare, from their computer or the task's Project, and resolves with the files added |
| `agenticos.removeFile(id)` | Takes a current input out of the task |
| `agenticos.openFile(id, {download})` | Opens an input or a result in the console's viewer, or downloads it |

Each rejects with a code: `no_task`, `read_only` (the person may only read this task),
`cancelled`, `busy`, `unknown_file`, `conflict`, `too_large`, `invalid` or `failed`.

A workflow takes files through **file** and **files** input fields on its Manual or API
trigger. In `agenticos.run`, such a field's value is the id of one of the task's
current inputs, or an array of 1 to 20 distinct ids; anything else, or a file with no
task open, is refused before the run exists. The console shows each file's name in the
confirmation dialog, with where the task keeps its files, and starts the run in the
task under one key, so a double click starts one run.

The run gets its own copy of each
file, so run retention never takes the task's; a retry and a workflow it calls get the
same files.

When the run succeeds, a background job delivers its output files as the run's own
principal: into the Project folder, or into the personal task. A principal who may no
longer write there delivers nothing, and the task's history says so. So does a
delivery the background job gives up on after its last attempt, whatever ended it. The
page's promise settles once delivery has finished, with the files in the result or the
reason none came.

A delivery that fails is shown on the task's results and on the Project's runs tab, with
the reason. **Save again** saves the run's files again as the person who presses it, if
they may continue the task; the run does not run again, and this works while the run's
files are kept. A delivery repeated after a crash finds the file it already wrote, byte
for byte, and writes no second copy.

A personal task's results open in the console's viewer side by side, so an HTML result
that loads a stylesheet or an image by a relative address finds the file the same run
delivered under that name.

Answers, history, delivered files and the task's own copies of its inputs stay until the
task is deleted. An operator who wants idle copies removed sets `APP_TASK_SCRATCH_DAYS`:
the copies of a task nobody touched for that many days are then removed, and adding a
file again continues it. Deleting a task removes its history and
its own copies, never the Project's files. Deleting the Project or the App deletes its
tasks.

### Limits and audit

| Limit | Value |
|---|---|
| Actions per page | 5 |
| Label | 60 characters |
| Runs started from one page | 10 a minute per person and page (`RATE_LIMIT_ARTIFACT_ACTIONS_PER_MINUTE`) |
| Declines before the console stops asking | 3 per opening of the page (reloading the frame keeps the count) |
| Outstanding work | the workflow runs' own admission quota, which also answers `rate_limited` |

Past a limit the person sees a message and the page gets `rate_limited`. Every start is
audited as `artifact.action_started` with the page, the version, the workflow or agent and the run
- never the input, which is the person's and is on the run itself. See
[governance](governance.md#audit) and [the security page](security.md#a-page-that-starts-workflows).

### A form on the public link { #public-form }

A public link and an embed run no actions: nobody there is a member who could confirm a
run. Such a page can still send what a visitor entered, through a workflow's
[Form trigger](workflows.md#from-a-form). The agent declares one form when it publishes,
with the `form` argument of `publish_artifact`: a workflow's id or exact name.

```json
{"form": "Contact request"}
```

The workflow must be bound in the agent's Workflows capability and runnable by the person
behind the publishing run, and it must start from exactly one Form trigger whose page is
published and not paused. Leaving `form` out keeps the current version's form, and `""`
removes it. Like actions, the form is stored with the version, only a run acting for a
member declares, changes or removes it, and a restore checks it again.

On the public link and in its embeds, and nowhere else, the page calls
`agenticos.submit(values)` - `AO.submit` in the page kit - with exactly the form's fields:

```js
AO.submit({ name: "Ada", email: "ada@example.com" }).then(
  () => show("Thank you"),
  (error) => show("not sent", error.message, error.problems),
);
```

The page still cannot reach the network. It posts the values to the page around its
frame, the public page or the embed document, which sends them to the link's form route,
`POST /api/v1/public/apps/<key>/form`, with the version the visitor was shown and, for a
link behind a password, the password.

The server checks that the link opens the page and
still serves that version, finds the form that version declares, and hands the values to
it as the form's own page would: the same fields, the same hidden trap field and the same
`RATE_LIMIT_FORM_SUBMISSIONS_PER_MINUTE`. The run starts as the member who published the
form, with the trigger **Form** (`form`), and records the page and its version, which the
steps read as [`source`](workflows.md#from-an-app).

Nobody is asked first, since the form is as public as its own link. The visitor sees every
value the page sent, as text, in a bar under the page, and whether it went. The page hears
a code, never the form's address, its title or its answer:

| Code | When |
|---|---|
| `sent` | The form took the values; the promise resolves with `{status: "sent"}` |
| `invalid_input` | A value is missing, unknown or the wrong type; `error.problems` lists `{field, kind}` when the form named them |
| `rate_limited` | The form or the link took too many requests this minute, or too much of the organization's work is in flight |
| `unavailable` | The version declares no form; the form is paused or its publisher can no longer run it; the link is off, expired or serves another version now; or the page is open in the console, where it runs actions instead |
| `busy` | The page's previous send has not been answered yet |
| `not_ready` | The page asked before its frame had loaded |
| `failed` | The request did not reach the server, or the server failed |

Pausing the form, turning the page's link off or publishing a version without a form stops
it at once. Replacing the form's own link changes nothing here: the page never knew it.

## One name, one link

An app you create in the editor gets a unique name automatically. An agent
identifies an app by its **name within the agent**, such as `weekly-report`
or `churn-dashboard`. Publishing under that name from chat, the API, a
[trigger](triggers.md) or a workflow updates the same app. A new name
creates a new page. Names use up to 64 lowercase letters, digits and hyphens.

The name is also **within the environment** the run answered from. A run in a
named [environment](environments.md) - `staging`, `dev` - publishes a page of its
own beside the default environment's, so trying a new version of an agent cannot
republish the page production readers have bookmarked. The environment is read
from the run itself, never from the model, and the list and the page name it.

The name is shared by everybody who runs the agent, but the page is not. A run
republishes an existing app only when the person it acts for owns it or
holds `artifacts:edit` on it - from the role or from an `edit` grant, the same
rule as managing it in the console. Anybody else's run is told the name is taken
and publishes under another one, so a colleague asking the same shared agent for
a `weekly-report` cannot replace the page behind your link.

The version list records publications separately from the draft's
[edit history](#create-and-edit-an-app).

- If an agent republishes identical content, queries and actions, the result
  says `unchanged`. This resets the retention period without adding a version.
- Only the newest versions are kept, `ARTIFACT_MAX_VERSIONS` of them (20 by
  default). An older version is removed when a new one lands - except one the
  public link is pinned to. A conversation that links to a removed version says
  the version is no longer kept and offers the latest one.

**Restore this version** puts a kept version back. A member who may edit the page
opens the version and restores it; that adds a new version with the old one's
bytes, so the history keeps what happened and the restore can be undone the same
way. Nothing new is stored. It is recorded in the audit trail. The new version
says where it came from: the version list shows it as `v4 · restored from v2`,
and the API gives its `restored_from` number, which a publish leaves empty.

## Supported formats

| Format | What is stored | What is served |
|---|---|---|
| HTML (`.html`, `.htm`, or `format: html`) | Published HTML, including the player and slide data for a Slides deck | The document with a short [platform script](#how-the-page-is-isolated) |
| Markdown (`.md`, `.markdown`, or `format: markdown`) | Published Markdown | A page with tables and isolated visual snapshots. Raw HTML is escaped. |

One version is one self-contained document of at most `ARTIFACT_MAX_BYTES`
(5 MiB by default). There are no multi-file bundles: inline your own script,
styles and images (as `data:` URIs) into the one file.

!!! warning "The page has no network"

    Scripts run, so a chart drawn by a library works. But the page cannot load
    anything from anywhere and cannot send anything anywhere - a CDN script, a
    web font from a URL and an API call all fail. The exceptions are the
    library set below, which the deployment serves itself, and the
    [live data](#live-data) the console hands a page that declared bindings.
    The tool tells the model this. It is deliberate, and
    [How the page is isolated](#how-the-page-is-isolated) says why.

### The library set

The deployment serves a few files beside every page, so the model stops pasting a
whole chart library into each one. A page loads them by a relative address, and
keeps working if the deployment later moves its content to another origin:

| Address in the page | What it is |
|---|---|
| `lib/chart-4.5.1.umd.min.js` | Chart.js 4.5.1, as `window.Chart` |
| `lib/d3-7.9.0.min.js` | d3 7.9.0, as `window.d3` |
| `lib/lucide-1.46.0.min.js` | Lucide 1.46.0 icons, as `window.lucide` - the console's own icon set |
| `lib/agenticos-3.css` | The page kit: the console's look for pages, light and dark, and the `ao-` components a page is built from |
| `lib/agenticos-3.js` | `window.AO`: Chart.js in the console's style, number formatting in the page's language, icons, tabs, `AO.onData`, `AO.records`, `AO.run` and `AO.onRun` for [actions](#actions), and `AO.onTask`, `AO.saveTask`, `AO.chooseFiles`, `AO.removeFile` and `AO.openFile` for [tasks](#app-tasks) |
| `lib/agenticos-2.css`, `lib/agenticos-2.js` | The previous version of the kit, kept for the pages published against it |
| `lib/agenticos-1.css` | The first version of the look, kept for the pages published against it |
| `lib/three-0.186.0/three.module.js` | three.js 0.186.0 as an ES module, with `addons/controls/OrbitControls.js` beside it - map `three` and `three/addons/` to them with an import map |
| `lib/mermaid-12.1.0.min.js` | Mermaid 12.1.0, as `window.mermaid` |
| `lib/leaflet-1.9.4/leaflet.js`, `leaflet.css` | Leaflet 1.9.4, as `window.L` - draws on the deployment's [map tiles](#visuals), when it has any |
| `lib/agenticos-map-2.js` | `window.AOMap.itinerary`: numbered pins shown in order and dropped one by one on request, a map 16:9 of the page's width, a line joining them, and cards for the stops - on map tiles, or as an outline of the stops without them. `lib/agenticos-map-1.js`, which drops the pins on load at one height, stays served for the pages that name it |
| `lib/agenticos-map-1.js` | `window.AOMap.itinerary`: numbered pins dropped in order, a line joining them, pause and replay, and cards for the stops - on map tiles, or as an outline of the stops without them |
| `lib/topojson-client-3.1.0.min.js`, `lib/world-atlas-2.0.2-110m.js`, `lib/agenticos-worldmap-1.js` | `window.AOWorldMap.draw`: a world map in SVG - countries shaded by a value, pins and great-circle routes - with no tile server; load them after d3, in this order |

Every name carries its version and is cached for a year. The files answer
`Access-Control-Allow-Origin: *`, because a module script is fetched in CORS mode
and a page in an opaque origin sends `Origin: null` - without it three.js would not
import. An upgrade adds a new
file beside the old one, so a page published against a version keeps getting it.
Nothing is fetched from outside the deployment, so an air-gapped one works the
same way. The files are listed in `backend/app/core/catalog/artifact_lib/`.

Version 3 keeps every class and call of version 2. It also forgives markup a
model writes loosely: a title, subtitle and meta line placed straight in the
header stack rather than spreading across it, a table built without `<thead>`
still gets its header row, and a message written into a table's wrap is padded.
It adds loading and note lines, a caption line, a live dot, lists, a toolbar
with inputs, and the header's icon and actions. Icons a script adds after the
page loaded, as a live page's records do, are drawn too.

The bundled **`artifact-pages`** [skill](skills.md) teaches an agent to use them:
the mandatory skeleton, every class of the kit, three templates (a dashboard, a
report and a live table drawn with `AO.records`), the house style, icons instead
of emoji, and how to change a page with `read_artifact`. A new organization gets
it with the other bundled skills, an existing one through `seed-skills`, and the
Apps capability's **Page style** tab in the Builder offers it. Edit the
skill to describe your own brand, and the agent follows it.

### The page contract and the publish warnings

The Apps capability and the `publish_artifact` tool explain how to write an
editable Markdown report, an HTML page or a slide deck. The instructions include
a page skeleton, common kit classes, Lucide icons and `AO.records` for bound
data. Agents can also define their own components and CSS. `artifact-pages`
offers additional templates and brand guidance. Loading the skill is optional.

On desktop, the **Apps** tab opens in chat as the agent writes a new page.
The agent's avatar and status show when writing gives way to publication.
When the model streams `content`, the panel renders a static preview of the
incoming text. Scripts and live data wait for publication. For a file path
or a patch, the panel shows progress until the version is available. You can
close the panel at any time and reopen it from the workspace. On a phone,
open it manually.

The live preview updates in place. The cursor and agent avatar follow the last
visible text. Scroll up to read a section as the agent writes. Scroll back
to the bottom to follow new text again. The chat card shows the title and
progress. After publication it shows the version, and the avatar stays in the
panel header.

A published HTML page is then checked, and the result carries a `warning` with
one line for each problem found. The page is published either way. The checks:

- no `<!doctype html>` as the first line, or no viewport meta;
- an `ao-` class, in the markup or named in a script, that the kit version the
  page loads does not define and its own `<style>` does not either;
- a table without `<thead>`, or without the `ao-table` class;
- `data-lucide` icons without `lib/lucide-1.46.0.min.js`;
- `AO.onData`, `AO.records`, `AO.run`, `AO.onRun` or one of the [task](#app-tasks) calls on a page that does not load `lib/agenticos-3.js`;
- a bound page whose script never calls `agenticos.onData` or reads
  `agenticos.data`, so it shows no records.

### Seeing the page: preview

`preview_artifact` draws the current version of a page as somebody opening it
would see it, 1280 pixels wide, and hands the model a picture and a written
report. The report gives each binding's data (records, cut, or unavailable and
why), whether the page asked for its data, uncaught errors with their line,
console errors and warnings, what the page's security policy refused, requests
refused, dialogs, and the publish warnings above. The picture is at most 2400
pixels tall; a longer page says how tall it is. A page still running after 15
seconds is reported as such, without a picture.

Each render admits at most 2,048 browser events, with at most 256 waiting to be
processed, including requests and console messages. Each event's ASCII-encoded
JSON payload is limited to 64 KiB, with a total of 1 MiB per render, including
already processed events. Exceeding a limit aborts the render, disposes its
browser context and returns no screenshot or PDF. Reduce repeated or large
log messages and requests before retrying.

The browser connection also limits incoming messages to 4 MiB. Screenshot
replies and streamed PDF chunks use this transport limit separately from the
event allowance.

The data is read as the person the run is for, exactly as the console would
read it for them, and counts against that person's data allowance. In a group chat
only an organization-wide page can be previewed, the same pages the list shows
there, and it is drawn without data. So is a page previewed by a run nobody answers
for - one an outsider started through a webhook, a form, a channel message, an
email or a repository event - whoever it executes as. A surface with nobody signed
in previews nothing.

The renderer answers requests with the page, the
[library set](#the-library-set) or a refusal. `preview_visual`, App previews and
PDF exports block map tiles, including visuals without images or live-data
bindings. Model-authored source can contain private conversation text, which
page-selected tile coordinates could disclose to the provider.

Use the bundled `AOWorldMap` SVG maps for network-free previews. Deployment-configured
street tiles are not fetched for these screenshots or PDF exports.

The picture needs a browser the operator runs, named by
[`ARTIFACT_RENDER_CDP_URL`](configuration.md#published-artifacts), and the backend's
`browser` extra. That setting is the operator's alone: it is separate from the
hosts a browsing agent may drive, and no agent can point a browser at it. Without either, the tool still returns the report, without the
picture, and says the deployment has no renderer. Turn **Preview screenshot**
off in the capability's settings for a model that cannot read images; the
report still comes back. `agenticos cmd doctor` says whether the renderer
answers.

Three more bundled skills build a **slide deck** as an app: `presentation-decks` (the varied 16:9 HTML deck from `artifact-pages`, with keyboard navigation, overview, palette selection and one slide per printed page), `deck-storyline` (the audience, the decision and a storyline of claims before any slide exists) and `deck-review` (titles that read as the argument, one message per slide, every number traced, readable from a distance). Use [Slides](#documents-and-slides) for an editable PowerPoint file.

## Visuals

A [visual](reference/capabilities.md#visuals) is an app that has not been saved:
a drawing an agent writes into the conversation with `draw`, shown under its
message while it is written. It is the same kind of document - an `html` visual is
a page, and an `svg` or `mermaid` one becomes a page that holds it - and it is
drawn with the same isolation.

**The frame.** `/api/v1/artifact-content/visual-frame` is one fixed page on the
content origin, served with the very policy every app's page gets. It holds no
drawing: the console posts the drawing into it as it streams, so nothing has to
be stored before it can be shown, and the isolation comes from the response
header rather than a `srcdoc` meta tag. While the call streams, the frame morphs
the markup in place with scripts and `on*` handlers removed; when it is complete,
it writes the whole document so its scripts run, exactly as the saved page will.
The frame reports its size, its errors and a heartbeat; a drawing that stops
beating is taken down rather than left to hold the tab.

**In the chat.** A drawing aligns with the message text and is at most 672 pixels
wide. The preview fits an SVG by its `viewBox` up to 480 pixels high and a page
up to 640 pixels high. It reserves the initial height until the first content
fades in. Progress appears above the drawing. If the agent revises it in the
same answer, you see only the latest revision.

Open the side panel from the top-right corner of the drawing or tap the preview
on a phone. In the panel, you can zoom and scroll, read the code, save to Apps
and download the SVG, HTML or Mermaid source. The agent receives rendering
errors during the turn. **Fix it** puts a request with the error in the composer.

For a finished SVG you can also copy the image or download a PNG 2000 pixels
wide with the same proportions. **Download** is disabled while your browser
prepares the PNG. If export fails, a message tells you how to try again.

**Open side panel** keeps a visual beside the conversation and composer on wide screens. The answer keeps one line in its place, naming the visual, with **Show here** to bring it back. Drag the panel's boundary, use the arrow keys to resize it, and switch between **Preview** and **Code**. Narrow chats use the full window. The same live page stays mounted through code and side-panel views and when you close the panel, so form inputs, sliders and 3D camera positions remain intact. Opening another visual selects it without resetting the previous page. Switching conversations ends that workspace.

The **Visuals**, **Browser** and **Files** tabs share this workspace. Switching tabs keeps the selected visual and file mounted, including their controls and scroll position. The browser session also remains selected; its live feed pauses while its tab is hidden. Automatic browsing does not replace a tab you selected. Opening an attachment selects Files, where **Back to all files** returns to the listing. Closing the workspace preserves its selection until you switch conversations.

**Check before saving.** Ask the agent to call `preview_visual` after drawing or revising. It returns a screenshot and rendering diagnostics from the same isolated renderer used by Apps. You can request phone width or dark mode. This checks a fresh copy of the source, not the current values in your live preview. It requires the deployment’s Apps renderer; without one, the tool explicitly reports that no screenshot was taken.

**Follow-ups.** A control in a drawing can hand the person's choice back to the
conversation - *Plan this stop*, *Use these numbers* - by calling
`agenticos.followUp(text)`. The drawing only asks. The console shows the exact
text under the drawing with *Send*, *Edit* and *Dismiss*, and it becomes the
person's message only when they click *Send*, a click the drawing cannot make
for them. A request arriving with no user interaction behind it - on load, on a
timer - is dropped, as is one over 2,000 characters, and while one waits a
second cannot replace it. Follow-ups are offered only in the chat:
`agenticos.canFollowUp()` is false in a shared thread, the widget and an app,
where `followUp` does nothing and returns `false`, so a saved drawing keeps
working.

**Maps.** With [`VISUAL_MAP_TILES`](configuration.md#published-artifacts) set, a
drawing or an app can draw on real map tiles: the deployment fetches each tile
from that server and serves it from its own tile path, `agenticos.map` says
where, and the map kit draws an itinerary on it with the server's credit
underneath. Without it, the same call draws an outline of the stops - pins and
the line between them, no streets - and so does a map whose tiles do not load.
The agent says so in its answer: that no map server is connected, and that an
administrator turns real maps on with this setting.
The map in an Apps list thumbnail shows every pin in place.

**World maps need none.** For anything about countries - customers by country, offices, a route between two cities - `AOWorldMap` draws a map in SVG from country outlines the deployment serves itself: no tile server, no network and no extra container. This is the default for new maps, including itineraries between cities. The agent loads the bundled country outlines and draws pins and routes without requiring configuration. Street-level maps remain an administrator opt-in through `VISUAL_MAP_TILES`; an unavailable tile service should fall back to this SVG map.

**Choosing the form.** The `visual-design` skill tells the agent when a drawing
is the right answer at all: text for a fact or advice, a Markdown table for
exact values, `create_chart` for numbers to see - so "now chart it" turns a
table into a native chart - and a drawing to explain how something moves, to
make a tool for the moment, or to follow places on a map. Its templates are a
diagram, an explainer with sliders, a 3D aircraft with pitch, roll and yaw, a
calculator and an itinerary; they show working wiring, not a look to repeat.
The skill has the agent pick a direction for each drawing - quiet and exact for a
diagram or a tool, editorial for an explainer, a lit world of its own for a scene
or a game, colour and type for a poster - rather than one style for all. An empty chat with an agent that draws opens on
one starter for each. Switching Visuals on in the Builder binds Charts too.

**Downloading one.** A file opened from disk has no frame around it, so the
download carries what the frame enforced. An SVG keeps the drawing and loses
what could run or reach out: scripts, handlers, embedded documents and any
reference outside the file. A page opens with the frame's policy ahead of
everything it wrote, and loads its libraries from this deployment's artifact
origin.

**Saving one as an app.** *Save to Apps* asks only for a title, filled in, and publishes the visual as a version of an app under the agent whose turn
drew it, in the environment that turn ran in, owned by the person saving it and
private to them until they share it.
The server rebuilds the visual from the transcript - revisions applied - rather
than taking bytes from the browser, so the app is exactly what the agent drew.
A new app's name is made from the title and is never one the agent already has
an app under (`-2`, `-3` are added), so two drawings with the same title make two
apps. A drawing saved before - or a revision of it - updates that app with a new
version, which is how a revision updates the page it was shared as. Over the API,
`name` on `POST .../visuals/{id}/publish` still picks the app. Saving takes
`artifacts:edit`.

**From a delegate.** A drawing stays in the run that made it, so an agent
working as another agent's delegate does not draw: `draw` tells it so, and it
describes the picture in its result for the agent it works for to draw in the
conversation.

## Who can open it

Every new app starts **private**. Owner, Admin, Builder and Operator roles
can also read private published pages because their `artifacts:view` has
[scope](permissions.md#scope) `ALL`. Members and Viewers can open their own
pages and pages shared with them. Reading a page alone never gives access
to its draft. Members with organization-wide edit rights, including Owners
and Admins, can edit private drafts.

Its link - the one the chat card and the agent's reply point at - opens the page
itself (from the chat card, in a new tab), filling the window under one strip with its title, its version and
**Share**. Nobody gets in through that link alone: it opens only for a signed-in
member the rules below already let in. It names the organization the app is
in (`?org=`), so a member of several lands in the right one.

To rename an app you can edit, click the title or choose **More actions →
Rename**. Press Enter or click outside the field to save, or Escape to cancel.
Renaming preserves the content and the link.

Under **Share**, anybody who may manage it can share it three ways:

| Reach | How | Who |
|---|---|---|
| Members or groups | `read` with optional [discussion access](#comments-and-suggestions), `edit` or `edit_data` | Members of this organization |
| The organization | Visibility set to the whole organization | Every member whose role reaches shared apps |
| Anyone with the link | **Create a public link** | Anybody holding the address, without an account |

Sharing and visibility use the same panel and the same rules as agents and
skills; see [Permissions](permissions.md). Managing an app - sharing it,
its public link and its settings, restoring a version, deleting it - needs
`artifacts:edit` on that app, from the role or from an `edit` grant.
Opening it needs `artifacts:view`.

The agent's `share_artifact` files a request. A person decides whether to
share the app. A first publication by an agent is private, and [live data](#live-data)
requires [consent](#consent-the-owner-decides-who-reads-the-data). To require
human approval for each agent publication, set `tool_approval` on
`publish_artifact` in the spec.

### Sharing a live page

Opening a [live page](#live-data) shows its data to anyone served it, read with the
owner's access rather than their own, so widening who can open it is the owner's
decision. The owner, or an Owner or Admin for them, widens it directly in the Share
dialog once the data is confirmed; any other editor's attempt becomes a
[request](#share-requests). Narrowing is open to every editor.

### The public link

A public link is `/a/<key>` on the console's own address, with a 192-bit random
key - the same rule the hosted chat page's key follows. It says nothing about who
published it or which organization it belongs to.

**Replace the link** issues a new key, and the old one stops opening anything at
once. **Turn off** removes it. Both are recorded in the audit trail. A page
somebody already has open keeps showing what it has, but reloading it, or opening
its content address again, answers 404 right away: the address names the link's key,
and the route checks that key on every load. The address's own lifetime,
`ARTIFACT_VIEW_TTL_SECONDS` (five minutes by default), is only the outer bound.

A revoked member is in the same position as before: they lose the app on their
next request, and a page they already had open stays for that same window at most.

Under the link, **Share** holds its settings. They stay when the link is replaced,
and a link turned off and on again keeps them:

| Setting | What it does |
|---|---|
| **Stops opening after** | A date after which the link opens nothing, as if it were off |
| **Shows** | The newest version, or one kept version pinned so a new publication does not change what people with the link already saw. A pinned version is never pruned |
| **Password** | Asked before the page opens. The link says nothing - not the title, not when it was published - until it is right. Stored hashed, never shown again; every attempt counts against the link's rate limit. Changing or removing it ends the addresses opened under the old one: they carry no data |
| **Sites that may embed it** | See below |

The card also says how many times the link was opened and when last. It counts
openings, not people: nothing about a visitor is stored. Every change to the
settings is audited, naming which settings changed and never a password.

### Embedding it on another site

A public page can be placed on an intranet page, in a wiki or on a client's site
with an `<iframe>`. List the sites under **Sites that may embed it** - scheme and
host only, `https://intranet.example.com`, or `https://*.example.com` for a
site's subdomains - and copy the **Embed code** Share then shows.

The code frames `/api/v1/artifact-embed/<key>` on the content origin: a small
document of this deployment's own, which frames the page in the same sandbox as
everywhere else. Its policy lets only the listed sites frame it, and the page's
own policy lets only that document and the console frame the page. With no site
listed, nobody can. A page behind a password cannot be embedded - the embed says
to open it on its own page instead - and nobody signs in inside a frame on
somebody else's site.

An embed carries a page's data on the same terms as its link; see
[Live data on a public link](#live-data-on-a-public-link). Adding a site widens
who reads that data, so it clears the data consent.

### Live data on a public link { #live-data-on-a-public-link }

The public-link expiry also rejects previously issued public content tokens before document bytes are loaded. A token minted just before the cutoff cannot extend that link by its own token lifetime. Member content tokens remain governed by member access and token expiry.

A [bound page](#live-data) shows its records on its public link and in its embeds only
when two separate decisions have been made, and a third check holds on every load.
Without them the public page renders as published, with every binding `unavailable`.

1. **The organization allows it.** An Owner or Admin turns on **Public pages with
   live data** in the organization's settings. It is off by default, it warns before it
   is turned on, and it must be changed signed in as themselves, never on
   somebody's behalf. It is a kill switch, not a reset: switching it off hides the
   data on every public page and embed at the next load and leaves each page's own
   consent alone, so switching it on again restores the pages whose consent still holds.
2. **The page's owner confirms it for the link.** Under the link's settings in **Share**,
   **Confirm data** opens a screen with what the members' consent shows - the
   served version's page queries in words, every linked table they reach - and
   who can read it: anyone with the link, with no account and no sign-in, whether a
   password guards it, when it expires and each embedding site. The owner, or an Owner
   or Admin for them, confirms it signed in as themselves; an `edit` grant is not enough.
   It needs the link to be on, the organization's switch on and the members' own
   [consent](#consent-the-owner-decides-who-reads-the-data) for that version. Any
   editor can withdraw it, signed in as themselves; an Owner or Admin cannot do it by
   impersonating one.
3. **Every gate holds on each load.** See [what an anonymous visitor gets](#what-an-anonymous-visitor-gets).

The confirmation is to the version the link serves - the pinned one, else the one
the page's audience is served - and is bound to two digests: the fingerprint of its page
queries and a digest of who the link reaches (the embedding sites, whether a password
is set, whether the link is on). It is refused with a conflict if either changed after the
screen was drawn. It is recorded under the owner's membership, and audited by table and
column names, never by row.

#### What voids it, and what does not

Whatever widens the audience or changes whose data it is clears the consent, audited
as `artifact.public_data_voided` with the reason. Turning it on again takes a new
confirmation.

| Voids the consent | Leaves it alone |
|---|---|
| Turning the link off, or archiving the page | Replacing the link's key: that changes the address, not the data |
| Removing the password | Changing the password, the link's expiry, or the pinned version |
| Adding an embedding site | Removing an embedding site |
| Handing the page to another owner | The organization's switch going off |
| Withdrawing the members' consent for the data | |

A different pinned version, or a republish that changes the page queries, does not
void the consent but stops it holding: the served version's fingerprint no longer
matches, so the public page shows no data until somebody confirms again. An expired
link holds nothing either.

The owner and the other editors see why in the strip above the page: the switch is
off, the link serves no version, the queries changed, the owner left or changed, the
members' consent is missing or the link expired.

#### What an anonymous visitor gets { #what-an-anonymous-visitor-gets }

A visitor is told nothing about why. Before anything is read, every load checks that
the link still has the key the address was minted for, that it has not expired, that
the password state is the one the address was opened under, that the version is still
the one the link serves, that the organization's switch is on, and that the page's data
consent and the members' consent hold. If any fails, the page renders with every binding
`unavailable` and no reason.

Then each binding is checked on its own: the owner must still
be an active member who reads the table, and the table must not have drifted from the
query. A binding that fails there is `unavailable`; the others still load.

The records are written into the page on load and are as of that load. The public page
and the embed have no Refresh and no data route, and the page cannot ask for more;
the visitor reloads to see a change. A rotated or removed key is a 404, not a page
without data, and a changed or removed password gives an old address a page without data.

#### The cache and the cap

An anonymous load costs table reads, so reads are shared. A binding's records are kept for
30 seconds in the memory of the API process, keyed by the version, the binding, the queries'
fingerprint and the owner's membership - **never in Redis**, because they are records. Every
gate above runs before the cache is asked, so a switched-off organization, a rotated key or
a withdrawn consent takes effect at once, whatever is kept. A failed or unavailable read is never kept.

The memory is bounded: `ARTIFACT_PUBLIC_DATA_CACHE_BYTES` (32 MiB by default) and 64 reads
per process, the least recently used dropped first, and a read larger than the budget is not kept.
Separately, each page may read from its tables `RATE_LIMIT_ARTIFACT_PUBLIC_DATA_PER_MINUTE`
times a minute (60) across all its visitors. A load that has to read from the tables counts once, so a
busy page is bounded by the cap and not by its audience. Past it, or while the process
already serves as many data loads as it may, a binding that needs a read comes back
`unavailable` for that visitor.

## How the page is isolated

App HTML can include scripts written by a person or generated by an
agent. The platform isolates the page from the console and the reader's
session.

- The bytes come from a separate route, `/api/v1/artifact-content/<token>`,
  that reads no cookie and no session. The token is signed, names one version,
  and expires in minutes. It is minted only after a grant or a public link
  admitted the caller.
- Every content response carries `Content-Security-Policy: sandbox
  allow-scripts allow-modals`, with no `allow-same-origin`. The page runs in an
  opaque origin, so it cannot read the console's cookies, storage or page, and a
  request it made would carry nothing of the viewer. That holds even when
  somebody opens the content address on its own.
- The same policy sets `default-src 'none'` and `connect-src 'none'`. The only
  remote source it names is the library set's own path on the content origin,
  for scripts, styles and fonts - and, on a deployment that sets
  `VISUAL_MAP_TILES`, images from its own tile path,
  `/api/v1/artifact-content/tiles/{z}/{x}/{y}`. That route takes three numbers,
  each checked against the zoom it can exist at, and fetches the tile itself, so
  a page never learns the tile server's address or key and can send it nothing
  it chose. `frame-ancestors` names only the console - and,
  for a page with a public link and embedding sites, the embed document and
  those sites. The frame in the console carries the same `sandbox` list as a
  second lock.
- There is no `allow-popups`. `connect-src` does not govern navigation, so a link
  that opened a new window would be a way to send what the page shows to an
  address the page chose. Instead, every served page gets a short platform script
  first: a click on a link to another site becomes a message to the frame's
  parent. The console and the public page show the full address and open it in a
  new tab only when the person agrees; the embed document does the same in a bar
  under the page. The page could send that message itself, so it is a request and
  never a permission - the person reading the address is what stands between a
  prompt-injected page and the address it would send its numbers to. A
  [follow-up](#visuals) is the same kind of request: the console shows the text
  and a person sends it.
- Live data reaches a member's page in two ways, both decided per viewer on the
  server. On load, the content route writes each binding's records into the page's
  platform script for the member the signed address names; a refresh arrives by
  `postMessage` from the console, which fetches it from the data route with the
  viewer's own session. The page's request carries a nonce that lets the console
  match each reply to the right page load; that is **correlation, not access
  control**. A public link or an embed gets its data only on load, written in by the
  server, and never asks for it: it has no data route and no refresh. See
  [live data on a public link](#live-data-on-a-public-link) and
  [the security page](security.md#a-pages-data-and-its-address).
- A page can ask to start a [workflow](#actions) through the same bridge, with
  `agenticos.run`. Public hosts require [visitor access](#visitor-access). In the console
  the request is **only a request**. The console accepts it
  from its own frame under the nonce of that load, matches it to an action the server
  listed for this viewer and the served version, and asks the person in a dialog before
  anything starts. The run is then theirs, so a prompt-injected page can make the person
  read a question, never answer it for them.
- On a public link and in an embed, a page that declares a [form](#public-form) can ask
  the page around its frame to send values to that form, again through `postMessage` and
  under the nonce of its load. The page's own policy does not change. The public page sends
  only to the link's form route, and so does the embed document, whose policy then allows
  `connect-src 'self'` and nothing more. The form's address never reaches the page.
- One signed address loads its page a few times a minute at most, counted per
  address before anything is read. The console and the public page mint a
  fresh address each time they draw the frame, and minting one through a public
  link is itself limited per link.

Cards in the **Apps** list use a cached image of the published version.
Without a screenshot renderer, the card shows the first slide of a native
presentation, omitting file attachments and charts that need live data.
Other pages open in a sandbox without scripts, interaction or live data.
Open the App to see charts drawn by scripts.

On top of that, a deployment can serve content from a **separate registrable
domain** by setting `ARTIFACT_ORIGIN` - for example
`https://agenticos-content.example.net`, routed to the same API. The page is
then on another site entirely. The opaque origin already isolates it, so this is
hardening a security review may ask for, not a requirement. Set the variable for
the backend and for the frontend, which adds that origin's content route to its
`frame-src`. See
[Configuration](configuration.md#published-artifacts).

## Archiving a page

Archiving takes a page away from everyone without losing it. Someone who may
edit the page chooses **Archive** from the **More actions** menu above it, and
a dialog says what that does before anything changes. The page, its versions,
its grants and its name are kept. Nothing serves it until it is restored, from
the same page. Archiving is audited as `artifact.archived`, and restoring as
`artifact.unarchived`.

While a page is archived, every path that would show it answers as though it
were not there:

- **The console.** Its view and its live data are refused, and so is a signed
  address minted before the archive. A reader who opens its link is told it is
  not available. Someone who may edit it sees when it was archived, with
  **Restore** and **Delete**.
- **Lists.** The Apps list and the dashboard widget leave it out. Choose
  **Archived included** on the list to see it, with a dashed ring round its page
  where a served page has a green one; a screen reader reads it as **Archived**.
  Only those who may edit it see it there.
- **The public link and the embed.** Both open nothing.
- **The agent.** `publish_artifact` refuses the name with a message naming the
  archive, so a run cannot start a second page under it. `read_artifact`,
  `preview_artifact` and `list_artifacts` treat the page as absent. A run that
  may not edit the page hears only that the name is not its to change.

Archiving turns the public link off, audited as `artifact.public_link_disabled`,
and clears its [data consent](#what-voids-it-and-what-does-not). Restoring does not turn
either back on. An address sent out before the archive stays dead until somebody
makes a new one from **Share**. The link's expiry,
pinned version, password and embedding sites are kept for that.

Over the API, `POST /api/v1/artifacts/{id}/archive` archives a page, and
archiving it again changes nothing. `POST /api/v1/artifacts/{id}/unarchive`
restores it, and answers `400` for a page that is not archived. Both ask for the
right to edit that page, a grant included. `GET /api/v1/artifacts` lists
archived pages, to those who may edit them, only with `include_archived=true`, and
`archived_at` on each page says when it was archived.

## Following a page

**Follow** on a page's bar puts a notice in your inbox each time it gets a new
version - an agent republished it with different content, or somebody restored
an older version. A republish that changes nothing tells nobody, so a schedule
that found nothing new stays quiet. The person whose run or restore made the
version is not told about their own change.

Following gives no access. Anybody who can open the page can follow it, and a
follower who loses access stops receiving notices without unfollowing. The
inbox checks access again when it is read, so a notice about a page that is no
longer yours to open disappears with that access. The notice can also be sent
by email; turn either channel off under **Settings → Notifications → App
updated**.

## Retention and deletion

Apps are a [retention class](governance.md#the-classes) of their own,
measured from the **last publication** - a report republished every week is
alive however old its first version is. Like every class, it keeps apps for
ever until an organization or the deployment sets a period.

Deleting an app - by hand or by retention - removes every version, its
stored bytes, its grants and its public link. An archived page ages and is
deleted like any other. Deleting the agent does not delete
its apps: they stay readable and simply have no publisher. Deleting a named
environment does the same to the pages published from it, so they never land on
the default environment's page of the same name. Deleting the organization
removes them. A deleted person's apps stay and lose their owner, the way
their agents and skills do.

The bytes live in the deployment's [file storage](configuration.md#uploaded-files-at-rest),
under `artifacts/<organization>/<artifact>/`.

## Limitations

- **One self-contained document per version.** No bundles, and no network from
  inside the page beyond the served library set and the [live data](#live-data)
  the console hands it.
- **Live data is bounded.** Each page can use five bindings with 1,000 records
  each and about 5 s per load. See the [limits](#limits). [Values copied at
  publication](#table-values-in-a-draft) stay fixed for that version.
- **Live queries use the owner's access.** Everyone who can open the page
  sees the same records. Page queries have no free-text search, no per-viewer
  filters such as "me" or "today", and no row or column restrictions beyond
  the query itself.
- **Public links and embeds need two confirmations for live data.** The
  organization must allow it and the owner must confirm it for the link.
  Until then, a bound page shows "unavailable". The data is read with the
  owner's access when the page loads, can be up to 30 seconds old and does
  not refresh. See [live data on a public link](#live-data-on-a-public-link).
- **A page acts only through its declared actions.** A form or a button has nowhere
  to send what it collects, except to start one of up to five workflows its publisher
  declared, which the person confirms every time and which run as them. It cannot
  call an API, write a record or send a message itself, and it gets back only a run's
  status and answer. See [actions](#actions).
- **An open page outlives a revoked grant by one signed-address lifetime**, five
  minutes by default. Turning a public link off or replacing its key ends it at the
  next load.
- **A link inside a page asks first.** It opens in a new tab after a person
  agrees; the page itself cannot open a window or navigate the console.
- **An embed needs the public link and no password.** Members cannot sign in
  inside another site's frame.
- **Removed versions are gone.** A conversation that links to a version older
  than the kept window can only offer the latest one.
- **Without a renderer the agent does not see its page.** The publish warnings
  read the markup and cannot tell how it looks. With one, the picture is a
  headless Chromium's: fonts and sizes can differ slightly from a reader's
  browser.
- **A visual draws only in the web chat and a shared thread.** A chat app gets a
  picture of it where `VISUAL_RENDER_CDP_URL` names a browser, and its title
  otherwise; the widget and an embed on another site show its title.
- **A shared thread shows its newest twelve visuals**, and no more than 16 MB of
  them between them. Anybody holding the link can open it as often as they like,
  so one view is bounded; a turn past either keeps its text and shows no drawing.

## Recap

- Editors work on a shared draft, review suggestions and publish a saved
  revision. Readers see published versions.
- An agent publishes with `publish_artifact`. Its environment and the page
  name determine which of its apps it updates. The link stays the same and
  you can restore any retained version.
- Private by default; shared with grants, the organization or a public link, by
  a person. The public link can expire, pin a version, ask for a password and be
  embedded on listed sites.
- A page can bind to a page query - a table, filters, a sort, a limit and fields -
  and show live data, read at view time with its owner's access, only once the owner
  has confirmed sharing it, and never stored in the page. Anyone with edit can
  withdraw that consent; widening who can open a bound page is the owner's, or a request.
  A public link or an embed shows the data only when an Owner or Admin has allowed it for
  the organization and the owner has confirmed it for the link, and clearing the link's
  audience clears that confirmation.
- A page can declare up to five workflows an agent has bound; its buttons ask the
  console to start one with `AO.run`, and the viewer confirms each run in a dialog
  that names the real workflow and shows every value. The run is the viewer's, with
  the `app` trigger, and the page reads back only its status and answer.
- The owner can hand a page to another member, who must confirm its data again.
- A short page contract in every Artifacts agent's instructions, and warnings in
  the publish result for what looks wrong in the markup.
- Served from a cookieless route in an opaque origin with no network but the
  deployment's own library set, links that ask before they open, and optionally
  a domain of its own.
- Archiving keeps a page and serves nothing of it, the public link off, until
  someone who may edit it restores it.
- A retention class of its own, measured from the last publication.

## Preview loading and sharing { #preview-loading-and-sharing }

Select an App card under an answer to open or close that version in the side
panel. **Open the app** opens the same version in a new browser tab or in the
mobile app. The card itself loads no document or thumbnail.

Visual previews reserve their space while the renderer loads and fade in only when rendering finishes; reduced-motion preferences disable the animation. App listings use cached, version-specific static thumbnails rather than executing every App again when returning to the list.

Temporary renderer failures and timeouts receive at most two automatic retries with increasing delays. An unconfigured renderer and refused access are not retried. Returning to a card or changing its visibility does not restart an exhausted retry budget. Successful images remain cached for their authorized version.

The Apps skill includes interactive HTML slide decks, print styles for PDF and reusable component examples. PDF export needs the configured renderer; a validation-only preview does not prove that a script executed successfully. Use the actual rendered preview to verify charts, tables and interactive content. For PPTX export, open a deck in the [slide editor](#documents-and-slides).

The platform MCP tool `create_app_public_link` requires edit access and explicit confirmation that the App may be shared publicly. It reuses an existing link and preserves its password, expiry and pinned version. Live data requires separate owner consent. A call is successful only when the API confirms the public URL.

The bundled presentation example uses five distinct compositions: illustrated cover, large metric, comparison, sequence and decision. The report example recomputes selected totals and its chart from the same counts. Visual design also includes a procedural product studio with beveled forms, material finishes, local studio lighting, assembly separation, named views and a WebGL fallback. These are adaptable HTML examples, not a PowerPoint or manufacturing-model export. Existing organizations receive skill revisions through the normal library update and review flow; locally edited copies remain protected.
