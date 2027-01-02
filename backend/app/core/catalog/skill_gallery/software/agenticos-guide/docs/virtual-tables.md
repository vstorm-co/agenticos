# Virtual Tables

Choose a table’s icon beside its name in the detail view. Its row on the [Tables home](#tables-home) and its dashboard row use the same mark. **Use default icon** resets it; the choice does not change columns, records or schema versions. The control follows the table’s management access, including task-board restrictions.

A **virtual table** is a typed table of records that an organization keeps for its
agents, [workflows](workflows.md) and integrations: orders to reconcile, files to
process, leads to follow up.

Tables are metadata plus JSONB. Nothing creates a physical SQL table, so making a
table costs one row, renaming a column changes no record, and no tenant can grow
the database catalog. Every read and write goes through one service,
`VirtualTableService`, so the console, agent tools, workflow nodes and the public
API share the same rules. This page describes the service and its HTTP routes
under `/api/v1/tables`; the OpenAPI document is the contract for them.


The table workspace fills the available area by default, without an expansion button. Record details slide up from the bottom on phones and open at the side on larger screens. Table rows sit directly below the toolbar, without a second frame or padded empty panel. The catalog fills the available page area and shows a pager only when more than one page exists.

On phones, **Table** shows record cards by default. A saved default or a link to a specific format takes priority. Tap a card for details or use its checkbox to select it. Use the grid button for inline edits or choose **List** under **Format** for compact rows. Search and add records at the bottom of the table.

Every table shows locked `created_at`, `updated_at`, `created_by` and `updated_by` fields from the record. They are the same properties shown above Markdown, not editable copies in cell values. Before the first update, `updated_at` displays the creation time. These fields stay visible when custom columns are hidden. Their names are reserved for newly added or renamed columns; existing legacy names remain readable.

Set a typed **Default value** in column settings or when adding a column. New records use it only when the field is omitted; an explicit value or null wins. Select defaults can name option IDs or labels when submitting a schema; the server stores IDs. Choose each option's color in its options list; **Automatic** keeps the original palette. Changing a color preserves option IDs and the column's meaning revision.

Quick add sits directly after the loaded rows in their scroll area. The console's CSV export includes the four record properties. API exports keep their existing shape unless `include_metadata: true` is requested. System properties are skipped when creating a table from an exported CSV; imported records receive fresh system metadata.

In a Markdown document, type `/` at the beginning of a line to search for a block: to-do, heading, list, quote, code, divider, table, image, video or link. Arrow keys and Enter choose a block; Escape closes the menu. Paste copied images directly into the editor. PNG, JPEG, GIF and WebP images up to 100 MiB are stored with the table, count against its storage quota and follow its current access grants. Images remain available when the table is archived, including references retained in record history.

A knowledge base picture an agent or a workflow writes as `![caption](picture:<id>)` is copied into the table on save, under the writer's access to the knowledge base, and is then shown to the table's readers like a pasted image; a picture the writer cannot read refuses the record as `INVALID_RECORD`. One write copies at most 20 pictures, each read once however many records and cells name it. The workflow step `convert.markdown_to_email` turns such a cell into an email body with its images attached inline, for an Outlook send.

The `user` and `agent` column types reference one organization member or accessible AI agent; `multi_user` and `multi_agent` reference up to 100 distinct identities. Choose by name from suggestions with avatars. Stored values are stable UUIDs, and membership or agent visibility is checked on writes and defaults. Single references support `eq`, `ne`, `in` and `is_null`; multiple references support `contains` and `is_null`. Identity columns are not sortable.

**Document templates** in a Markdown field opens that column's reusable library. Save the current document, customize a starter, edit or delete named templates and choose a default. A selected default supplies new records automatically; editing it never rewrites existing documents. Each column holds up to 10 templates with at most 100,000 characters in total. Ordinary record properties stay above document bodies in the record panel.

Selecting records shows a floating bar at the bottom of the grid, without shifting it: how many records are selected, a control that clears the selection, and **Delete**. Escape clears the selection too, unless a menu, dialog or field being typed in takes it first.

The first column numbers the rows; in a table you can edit, a row's number turns into its checkbox when you point at the row, and every row shows its checkbox once one is ticked. The record opener stays pinned beside it, even in a horizontally scrolled table, and appears on hover on a desktop.

A record's side panel shows created and updated times and authors, with avatars. A record's own page keeps them in **Activity**: its title is edited in place, fields that were empty when it opened wait behind **Show empty fields**, and a document's tools appear while you write in it. A document with text opens in Preview, an empty one in Write. Every column heading carries its type's icon, the system columns' included, and the view picker shows how many records the view holds.

The row under the records reads **Calculate** in every column. Choose what it works out from its menu: **Count**, **Empty** and **Filled** for any column, **Checked** and **Unchecked** for a yes/no, and **Sum**, **Average**, **Min** and **Max** for a number, integer or rollup, written the way the column's cells are.

The grid loads records a page at a time as you scroll, so a figure covers the records loaded so far: until every matching record is loaded, the figure is underlined with dots, and its tooltip and its menu say how many records it covers. The choices are remembered per table and view in this browser; they are not saved with the view, and other people sharing the view pick their own.

## External clients { #external-clients }

Write provenance is recorded separately from the member authorizing it. New writes store `created_source` and `updated_source` with the source kind, ID and display name: person, agent, API key, workflow or system. The console shows a person's avatar, an agent's portrait, or an API/workflow icon beside the name in system columns and document properties. Creating sets both sources; later writes preserve the creator. Existing records retain their recorded member without inventing a historical origin. These fields cannot be supplied through record inputs or Markdown.

Organization API keys are accepted on `/api/v1/tables`. Send
`Authorization: Bearer aos_…`; the organization comes from the key. Reads need
`tables:view`, record and schema writes need `tables:edit`, and creating a table
needs `tables:create`. The issuer's current access and the key's scopes both apply.
Receipts and history name the issuer; a key cannot widen their access. An inaccessible
table answers `404`, a missing collection permission `403`, a stale revision `409`,
and an invalid query or record `422`. Retrying a record write with the same
`Idempotency-Key` and body returns its original outcome without another created event.

`POST /api/v1/tables/{id}/records/query` accepts `columns` (up to 100 live column
IDs) alongside filters, sort, skip and limit. Only those cells and link labels reach
the response. `null` keeps the full record; `[]` returns metadata only. Computed
columns are evaluated before projection, so their dependencies need not be selected.
The same records immediately appear in the console; table-trigger dispatch is
asynchronous and never delays the CRUD response.

## The Tables home { #tables-home }

**Tables** lists every table you can open in one list, newest change first; **Belongs
to** says whose each one is. **Filters** narrows it to **Mine** (tables you own and
your own task board), **Organization** (tables everyone in it can open), **Agents**
(agent task boards, and tables holding a record an agent made or changed last; a
record a person changed after the agent no longer counts), **Projects** (project task
boards and tables linked to a project) or **Shared with me**, each with its count.
A table can count in more than one. The filter is kept in the address (`?scope=`),
so a link opens it.

**New table** first asks what to start from: **Blank table**, **Task board** or a
template. A template makes a table in one step and opens it. **Note**, **Calendar**,
**Roadmap**, **CRM** and **Meeting notes** each bring their columns and shared views,
the first one the default; a name already taken gets the next number. A roadmap's
**At risk** status is yellow, which a timeline marks. **Task board** opens your own
board instead of making another, and **Blank table** opens the column dialog.

**Sprints** makes two tables: a backlog, whose records get a numbered **Key** and
carry points, an epic, a person, an agent, dates and a rank, and a table of sprints
with their start and end, which the backlog's **Sprint** column links to. The second
takes the name the console gives it in your language, numbered when taken. The
backlog opens on its **Sprint board**, which runs in sprints, beside **Backlog**
(records in no sprint), **By person**, **Timeline** and **All work**.

**Tables** shows your private task board first when it matches the search and
filters. Other tables follow in order of their latest change, including record
edits. Each card shows who owns the table, its views, its size and who last
changed it, including the agent's name if an agent made the change. On a wide
screen the card opens with the table's first three columns and newest records.
Use **Filters** to narrow the list by owner.

Above the matching tables, **Pages** lists records whose titles match your
search, most recently changed first. Each result opens as a [page](#record-page).
Only tables with a document column contribute results.

The routes behind it: `GET /tables?scope=` with `sort=home` and the `scopes`
counts and `previews=true` for the cards' first rows, `GET /tables/templates`, `POST /tables` with `template`, and `GET /tables/pages?search=` for pages by title. A page's
title is its table's first text column; the search reads the 200 tables you changed
most recently.

## How a table is built { #how-a-table-is-built }

| Part | What it is | Identity |
|---|---|---|
| **Table** | A name, an owner, a visibility and grants, like a [context file](context.md) | `id`, stable |
| **Schema version** | An immutable snapshot of the columns. A change appends version N+1 | `version` |
| **Column** | A label, a type, whether it may be empty, an optional default | `id`, stable |
| **Option** | One choice of a select column | `id`, stable |
| **Record** | Cell values keyed by column id, a revision and an optional `external_id` | `id`, stable |

Values are keyed by the column's **id**, never its label. A rename therefore
rewrites one schema version and no record. A record remembers the schema version it
was last written under.

A record stores only the cells that hold a value. A cell sent as `null` is cleared,
and a read shows nothing for it. On a create, a column's default fills only the cells
you leave out; a cell you send as `null` stays empty.

## Column types { #column-types }

| Type | Stored as | Filters |
|---|---|---|
| `text` | Text up to 1,000 characters | `eq` `ne` `contains` `starts_with` `in` `is_null` |
| `long_text` | Text up to 100,000 characters | the same as `text` |
| `rich_text` | Markdown source up to 100,000 characters | the same as `text` |
| `email` | An address with one `@` and a dot in its domain, up to 254 characters | the same as `text` |
| `url` | An `http` or `https` address with a host, up to 2,048 characters | the same as `text` |
| `phone` | Digits, spaces and `+ ( ) - . /`, at least five digits, and an extension such as `x12` or `ext. 12` at the end. A pasted non-breaking space, typographic dash or `tel:` prefix is stored as a space, a hyphen and nothing | the same as `text` |
| `number` | A finite number | `eq` `ne` `lt` `lte` `gt` `gte` `in` `is_null` |
| `integer` | A whole number, at most 2^53 - 1 | the same as `number` |
| `rating` | A whole number from 1 to 5 | the same as `number` |
| `boolean` | `true` or `false` | `eq` `ne` `is_null` |
| `date` | `YYYY-MM-DD` | the same as `number` |
| `datetime` | ISO 8601 with a time zone, stored as UTC | the same as `number` |
| `single_select` | The id of an option | `eq` `ne` `in` `is_null` |
| `multi_select` | A list of option ids | `contains` `is_null` |
| `link` | A list of up to 100 record ids of the table it links to | `contains` (a record id) `is_null` |
| `lookup`, `rollup` | Nothing: worked out when a record is read | none |
| `formula` | Nothing: worked out from the record's other columns when it is read | none |
| `autonumber` | A whole number the table gives each record when it is created | the same as `number`, without `in` and `is_null` |

Text is stored exactly as sent. Leading and trailing spaces, line breaks and
whitespace-only values are the user's data, so they are not trimmed. Only a length
limit applies, and the NUL character is refused, in cells and equally in names, labels,
descriptions and external ids, because PostgreSQL cannot store it.

A refused value names its column by its label in the refusal's message, and
`details.fields` keeps the `values.<column id>` path. In the console a refused
value stays in its cell, or its field in the record panel, with the reason under
it.

Comparisons match only cells that hold a value. Use `is_null` to find the empty ones.
`contains` and `starts_with` take a piece of a value, so `@example.com` finds the
addresses at a domain in an `email` column.

An agent's table tools and a workflow's table steps name a choice by its option's
label instead, matched case-insensitively: they write and filter by label, and read a
record's choices back as labels, an archived option's too. A value naming no live
option is refused with the options the column has.

### Automatic numbers { #automatic-numbers }

An **Automatic number** column (`autonumber`) gives each new record the next
number of its table, 1 first, so an item can be called `AOS-431`. Its optional
`prefix`, a letter followed by up to nine letters or digits, is only how the
number is shown: the console and an export show `AOS-431`, while the cell, a
filter and a sort hold `431`. Nobody writes the number, through the console, the
API or an agent, and a restore leaves it as it is. A number is never given twice,
not even after its record is deleted.

Adding the column, or bringing it back from
the archive, numbers the records that hold none, oldest first, each as a new
revision. It can become text, a number or a whole number; nothing becomes one.

### Rich text and Markdown { #rich-text }

Choose **Rich text (Markdown)** for notes with headings, lists, tasks, tables, links and code. Clicking its cell opens the record. **Write** offers a document text area and a toolbar for bold, italic, links, images and video; **Preview** uses the chat renderer for links and images, and direct HTTP(S) MP4, WebM or Ogg links become videos with playback controls and no autoplay. Raw HTML is not executed. On wider screens, **Expand editor** opens a larger workspace. Saved documents start in preview; **Write** switches to editing.

Kanban cards move with a pointer preview and destination highlight, animate between lanes and appear in the target lane while saving. A refused write restores the prior lane and preserves conflict actions. The Move to menu remains available to keyboard users.

Document properties sit above the Markdown editor. **Created**, **Last updated** and **Created by** come from the record and cannot be changed through Markdown. The last-update date follows record writes, including changes to other cells; it falls back to the creation date before the first update.

Store document properties in typed table columns; the Markdown editor no longer adds or edits YAML properties. New notebook templates contain only Markdown. Existing imported headers are retained byte for byte during body edits, so removing the property editor does not discard historical data. Automatic dates and source identities still come from the record.

Choose a default document template when creating a rich-text column or in **Columns**. Start from a blank document, note, meeting notes or project brief and customize the text. This uses the column's existing `default`: console, API and workflow creation apply it when the cell is omitted. An explicitly supplied value, including an empty string, wins. Changing the template affects new records only. **Use column template** replaces an existing document body after confirmation and keeps its properties. Text queries and conversions retain their existing contracts.

## Links, lookups and rollups { #links-lookups-and-rollups }

A `link` column holds records of another table, or of the same one, named by
`link_table_id`. Writing one checks that each record exists in that table and
that the writer can see it, so a link cannot be used to learn which ids a
private table holds. A record reads its links back named, in `links`, by each
linked record's first text value, then its external id. A linked record deleted
since simply drops out.

A `lookup` reads one column of the linked records through a link column of the
same table (`link_column_id`, `target_column_id`): the values, a choice by its
label. A `rollup` works one out: `count` the links, or the `sum`, `avg`, `min`
or `max` of a column of numbers - `min` and `max` also of dates. Both are worked
out when a record is read and never stored, written, filtered or sorted by.

What a lookup shows goes no further than its reader may: a linked table the
reader cannot see leaves the links unnamed and every lookup and rollup through
them empty. A link keeps its table for life. A lookup reads a column holding
values, not another link or lookup, and archiving a link column is refused
while a lookup or rollup still reads through it. An export writes a link by the
names of its records, and a lookup by what it read.

## Formulas { #formulas }

A `formula` column works a value out from the record's other columns:
`{Price} * {Quantity}`, `IF({Total} > 100, "large", "small")`,
`ROUND({Total} / {Count}, 2)`, `DAYS({Due}, TODAY())`. A column is named by its
label in braces, and renaming it rewrites every formula that names it. A formula
calculates with `+ - * / %`, compares with `= <> < <= > >=`, joins conditions with
`and`, `or` and `not`, and calls `IF`, `ROUND`, `ABS`, `MIN`, `MAX`, `CONCAT`,
`LEN`, `UPPER`, `LOWER`, `DAYS` and `TODAY`. A choice reads as its label.

It may read any live column holding values, a lookup's or rollup's result
included, but not a link or another formula, and a column a formula reads cannot
be archived. Saving the schema checks the formula and says what is wrong with
it. A value it cannot work out - a division by zero, text in a sum, an empty
cell - leaves that record's cell empty. A formula is worked out when the record
is read, like a lookup, and is never stored, written, filtered or sorted by.

Decimals are written with a dot, `{Price} * 1.23`, in every language: a comma
separates a function's arguments, so `{Price} * 1,23` is refused with that hint
rather than read as a number, and so is a call it gives one value too many, as in
`IF({Price} > 0,5, "yes", "no")`.

A call's count of values is checked when its formula is saved:
one saved before that check keeps working, and the table's other columns can still be
changed, until someone edits that formula. A refusal names a stable `details.formula.reason`,
such as `decimal_comma` or `not_a_column`, which the console uses to say it in
the reader's language. The console shows numbers, a formula's included, with the
reader's decimal separator - `12,177` in Polish - and leaves a four-digit number
ungrouped.

## Changing a schema { #changing-a-schema }

`PUT /tables/{id}/schema` takes the full list of columns the table should have, and
the `expected_version` the caller last read. The service reconciles it with the
current columns:

- A column with an `id` is that column. A column without one is new.
- A column's **type changes only to one its values read as**, and the change
  rewrites every record's value. Any value becomes text; text becomes a number, a
  yes/no, a date or a single select when it says one - a select gains an option per
  distinct value; a whole number becomes a number and back when it is whole; a date
  becomes a date and time, and a date and time becomes the day it falls on in
  `time_zone`, an IANA zone that defaults to `UTC`; one choice becomes several and
  back when there is one. Any other change is refused.
- A change some value does not survive is refused, naming how many and one example,
  and nothing is written - unless the column's id is in `clear_unconvertible`. Those
  cells are then emptied, and each record's history keeps the value it held. A
  required column is never emptied: make it optional first.
  `POST /tables/{id}/schema/preview` takes the same body and writes nothing. For each
  column changing type it answers how many values stay, are rewritten and do not
  convert, with up to three examples of each and `can_clear`.
- Something that uses the column refuses a type change as it refuses an archive. A
  record whose value reads differently in the new type moves to a new revision, so an
  edit against its old value is a conflict, and its history records the change under
  the person who made it; a value the change leaves as it was keeps its record's
  revision. A type change fires no [trigger](#triggers): one schema edit does not
  start a workflow per record.
- Text becomes an `email`, `url`, `phone` or `rating` column when every value reads
  as one, and a number becomes a rating when it is a whole number from 1 to 5. Each
  of them becomes text again, and a rating a number.
- Nothing is deleted. A column or option left out is **archived**: its values stay
  readable and filterable, and writing to it is refused with `ARCHIVED_COLUMN`.
- Archived ones count toward the limits. A table holds at most 100 columns and a select
  column at most 100 options, archived included. A change that would exceed either is
  refused with `INVALID_SCHEMA` and appends no version, so replacing a full list of options
  is not possible; add a new column instead.
- A new required column needs a default, since existing records hold nothing for it.
  An existing column cannot become required while any record has no value for it, and a
  required column cannot come back from the archive without a default, because records
  written while it was archived could not hold one.
- A stale `expected_version` is a `SCHEMA_VERSION_CONFLICT`.
- A submission identical to the current columns, with the same ids, order, labels and
  options, changes nothing: no version is appended and the current table is returned. A
  reorder or a changed label is a change.

Apart from a type change, records are not rewritten. A record written under version 1 stays readable and
editable under version 4; a required column it never held takes its default the
next time the record is edited.

Each column carries a read-only **`revision`**, which is `0` for a new column and for
every column that existed before it was added. It counts the changes to what the
column's values *mean*, so a published [page](https://vstorm-co.github.io/agenticos/artifacts/#live-data) can tell that
the column it was published against is no longer that one. It goes up by one on:

- a type conversion;
- a change to a formula, compared after a rename has been written through it, so renaming
  a column that a formula reads does not count, but another column taking over the label does;
- a different link, lookup or rollup target, or a different aggregate;
- archiving or restoring the column, or archiving or restoring one of its select options.

A new label, default or requiredness, a relabelled select option and a new option leave it
as it was. A filter holds option ids, so none of those changes what a filter matches. A
`TableRead` column can be sent back in a schema change as it came: the field is accepted and
ignored, and only the change itself sets it.

A record write and a schema change or archive of the same table take turns: the write
waits for one in flight and is then judged against what it committed, so a record never
lands in a table archived a moment earlier.

Archiving a column, or the whole table, first asks every registered dependency
checker whether something the caller can both see and change still uses it. Saved
views (see [saved views](#saved-views)) and the workflows that read or write the table
register theirs in `app/services/virtual_tables/dependencies.py`, and so do table
triggers, which block whoever archives: a trigger filtering on a column that is gone
would come back broken.

A refusal lists each dependent in `SCHEMA_DEPENDENCY` with its
`kind`, `id` and `name`, and `name` is null for a trigger in a workflow the caller
cannot open. The console lists them in the dialog that asked, a workflow as a link to
it. Any other dependent is never named and never blocks the caller: its feature copes
with the change instead.

## Archiving and restoring a table { #archiving-a-table }

A table is never deleted; it is archived. An archived table keeps its records,
columns, views and history, and every read still answers. Every write is refused with
`TABLE_ARCHIVED`, whoever asks: no record is created, changed or deleted, and neither
its name nor its columns change. Its name is free for a new table, and it still counts
toward the organization's [table limit](#limits-and-retention).

In the console, a member who can edit the table finds **Archive table** in the
**More actions** menu on its page. The dialog says what archiving does before anything
changes. A published workflow that still reads or writes the table, and that the
caller may edit, refuses the archive with `SCHEMA_DEPENDENCY`, and the dialog lists it
as a link. Saved views and triggers block only a column archive.

An archived table's page says when it was archived. For a member who may edit the
table, the notice carries **Restore**, which brings it back under its name; anyone
else reads its records and is told who can restore it. **Recent** on the Tables home lists
live tables until **Archived included** is chosen above it, and marks an archived one
**Archived**.

| Action | Route | Refused with |
|---|---|---|
| Archive | `POST /tables/{id}/archive` | `SCHEMA_DEPENDENCY` (409) while something uses the table. Archiving twice is not an error. With `?unchanged_since=`, `CONFLICT` (409) if a record, view or the schema changed after that moment, naming who |
| Restore | `POST /tables/{id}/unarchive` | `BAD_REQUEST` (400) when the table is not archived; `ALREADY_EXISTS` (409) when a live table took its name meanwhile |

Both need the right to edit that table, by role or by a grant on it, and anyone else
gets a 404. `can_edit` is false on an archived table, so `TableRead.can_restore` says
whether this caller may restore it. Each is audited, as `table.archived` and
`table.unarchived`, and counts toward the table write rate limit. A name taken
meanwhile is changed on the live table first, because an archived one cannot be
renamed.

## Records and revisions { #records-and-revisions }

Every record has a `revision`, starting at 1 and rising with each change.

| Operation | Route | Needs `expected_revision` |
|---|---|---|
| Create | `POST /tables/{id}/records` | No |
| Update named cells | `PATCH /tables/{id}/records/{record_id}` | Yes |
| Delete | `DELETE /tables/{id}/records/{record_id}?expected_revision=` | Yes |
| Upsert | `PUT /tables/{id}/records/by-external-id/{external_id}` | Only when the record exists |
| Read, exists | `GET .../records/{record_id}`, `.../by-external-id/{external_id}`, `.../exists` | No |

An update or delete that names an old revision is refused with `REVISION_CONFLICT`
(409) and `details.current_revision`; nothing is overwritten. Read the record again
and retry. An upsert that finds an existing record and no `expected_revision` gets
`REVISION_REQUIRED` (428), again with the revision to send.

An external id is 1 to 255 characters and may contain `/`, as in `2026/ORD-1`. It cannot
contain NUL or a line break. The service checks this as well as the routes. Over HTTP the route refuses it first,
with `VALIDATION_ERROR`; a caller that uses the service directly gets `INVALID_RECORD`.

Concurrent upserts of one external id create one record. The loser finds it and is
answered as an update: it needs the revision, or it is told which one to send.

An update that would leave every cell as it is changes nothing. The revision stays, no
history row or receipt is written, and the current record is returned. A stale
`expected_revision` is still a conflict, because it is checked first. An upsert that finds
the record follows the same rule.

A delete is a hard delete. The record's history stays until its retention removes it.

### History and restoring a revision { #record-history }

`GET .../records/{record_id}/revisions` lists a record's changes, newest first. Each
names its revision, whether it created or updated the record, when, and who or what
made it: a person, an agent, a key or a workflow. An update lists only the cells it
changed, before and after. Older rows, from before history kept its source, name only
the member the write ran as.

`POST .../revisions/{revision}/restore` with `expected_revision` puts the cells back as
they were at that revision. It is an ordinary update in the caller's name, so it needs
edit access and writes a new revision. Computed and archived columns keep their current
values. Once retention has removed that revision or a change since it, or when a column
it would put back has changed type since, even while the cell was empty, the restore is
refused with `BAD_REQUEST`.

### Comments { #comments }

Anybody who can view a table can read and write comments on its records under
`.../records/{record_id}/comments`. A comment is Markdown of up to 10,000 characters.
A reply names its thread's first comment in `parent_id`; threads are one level deep.
Only the person who wrote a comment may change it. A comment an agent or a key wrote
keeps its wording. Its member, or anyone who may edit the table, may delete it.
Deleting a thread's first comment deletes its replies, and deleting the record deletes
its comments.

`mentions` names members. Each one who can open the table is notified, with a link to
the comment. The response lists the others in `unreached`. A comment never grants
access. A notice disappears from the inbox once its reader loses access to the table.
A member may write or change at most 20 comments a minute, beside the table write
limit, since each one can notify everyone it names.

### What links to a record { #linked-from }

`GET .../records/{record_id}/linked-from` lists up to 50 records of other tables whose
link column names this record, each with its table, column and title, and the projects
that hold the record's table. Only tables the caller can view and projects they can
open are listed. `has_more` says the list stopped at its limit.

## Editing records in the console { #editing-in-the-console }

The catalog and the Table, Kanban and List views share a panel with search and saved-view controls. **Add record** uses two columns on larger screens and one on a phone; long text and linked records keep the full width. The record side panel uses the console's shared keyboard and focus handling. **Columns** folds existing select options behind their count. A failed record request offers **Retry**.

The catalog's cards say how many records and live columns each table has, who may
reach it and when it last changed. On a table's page, each header shows its column's
type by an icon, numbers sit right-aligned, and dates read as your locale writes
them. The record panel is titled by the record's first column and says when it was
added and last changed.

Clicking a table's name at the top of its page renames it, as does **Rename** under
**More actions**: Enter or clicking away saves, Escape leaves the name as it was, and a
name another live table already has is refused under the field, with the attempt kept.
Only a caller the table's `can_manage` allows sees either; on a task board that is an
owner or admin, or the leader of the board's scope.

A member who can edit the table adds, changes and deletes records from its page.
**Add record** asks for a value per live column, typed as the column is. A column that
is required and has no default is marked `*` and must be filled before the record is
written; any other column left empty takes its default. Clicking a cell edits it in
place: Enter or clicking away saves it, Escape leaves it unchanged, and a yes/no that
cannot be empty flips with one click. The arrow keys move between cells, and the
expand button at the start of a row, beside its number, opens the whole record.

The line under the grid adds records as you type: what you type goes into the first
text column, and Enter creates the record and leaves the line ready for the next. A
table with another required column opens **Add record** with the typed value filled
in instead, so nothing is written until every required value is there.

Each edit is one `PATCH` against the revision on screen, so an edit that loses to a
newer change is refused rather than written over it. The record then opens with the
refused value kept beside **Reload and reapply**, and the record read again: the field
says what it holds now, who changed the record last and when, and the panel's title
follows. Ticking rows offers **Delete** for
all of them, each against its own revision: a record someone changed meanwhile is
kept, and the console says how many were. The record panel deletes one record the same
way.

A delete waits a few seconds with **Undo** in its notice before it is sent; the
records leave every view at once, and Undo brings them back untouched. A member who can only view the table sees the same grid read-only, and clicking a
row opens the record.

For a member who can edit the table, a column's header opens a menu. **Sort ascending**
and **Sort descending** order the grid by it, and **Hide in this view** takes it off the
screen until the hidden-columns button shows it again; **Save view** keeps both.
**Rename** and **Archive column** change the table for everyone, each as the same new
schema version the Columns dialog would write, and an archive something still uses is
refused, with the workflows, views and triggers listed in the dialog. The **+** after the last column adds one, optional to begin
with.

**Change type** offers only the types the column's values convert to, and shows
what the change does before anything is saved: how many values are rewritten and stay
as they are, a few examples, and how many do not convert. Those are emptied only once
the box under them is ticked, and a required column holding them keeps its type until
it is made optional. **Columns** shows the same preview under each column whose type
changes.

In **Columns**, **Required** makes a column need a
value, and an archived column moves under **Archived columns**, where **Restore** brings
it back with its values.

Reading the comparison keeps unsaved edits in other fields and their original revision. A later conflict reads a new comparison; a response for a record you closed cannot close another record. Long values show a shortened preview.

### A record as a page { #record-page }

**Open as page** at the top of the record panel opens the record at
`/tables/{table_id}/records/{record_id}`, a page with an address of its own to bookmark
or send. It reads as a document: the record's name as its title (a numbered record's
first text, with the key in the breadcrumb), its fields as a strip of properties
that show a field only when you point at it, and a rich text column last as the
record's document.
Each field saves on its own against the record's revision, as in the panel, so a change
someone made meanwhile is shown beside your edit rather than overwritten. **Open as
row** goes back to the table with the panel open. On a task board you may edit, **Mark done**
finishes the task from its page.

Under the document, **Comments** holds the conversation about the record: **Reply** keeps
a thread together, and typing `@` in the comment box, at the top of the thread, names a
member from the same menu as the chat's, who is told if they can open the table. A notification links to its comment, which the page scrolls to and marks.

**Activity** lists each change with who or what made it and the cells it changed, a
select's values in their options' colours, and
**Restore** puts an earlier revision back after asking, unless a column it would put
back changed type since: the values written before the change are in the old type.
**Linked from** lists the
records of other tables that link here and the projects that hold the table, and is
left out when there are none.

The `@` menu offers **Agents** too: a comment that names an agent with `@` asks it. The
agent runs as you, against your budget and with your access, and reads the record and the
thread so far as data. While it runs the page shows that it is answering; if the run fails
it says why. Its answer is not posted by itself: only you see it, in the thread, until you
choose **Post answer**, which posts it there as the agent, or **Discard**.

The agent read
what anyone who may comment wrote and acted with your authority, so you read its answer
before the thread does. For the same reason every change it would make, through the
platform's own tools or any MCP server it is bound to, a comment included, waits for your
approval, and it cannot read your agenda, your chat accounts, the approvals waiting for
you or a project's files. Agents it delegates to are held the same way.

Through the API this is a new comment's `ask_agent_id`, and `asked` is the run request to
poll. `GET .../comments/answers` lists the answers waiting for you,
`POST .../comments/answers/{request_id}` posts one as the agent and `DELETE` on the same
path discards it. Each answer is decided once. An API key reaches these three only when
issued for `agents:run`, as it reads a run request, and an answer waits for the credential
that asked: one asked through the console is not listed to your keys, nor one asked
through a key to the console or to another key.

### Live blocks in a document { #document-blocks }

Typing `/` at the start of a line in a document offers three live blocks beside headings,
lists and the rest. **Linked view of a table** shows another table's rows as a table, a
list, a board or a calendar, optionally through one of its saved views and only for the
records whose link column points at this record. **Chart from a table** counts that
table's records, or sums one of its number columns, per value of another column.
**Mention a record** puts a link to a record's page into the sentence.

````text
```table-view
table: <table id>
view: <saved view id>
layout: board
links-here: <link column id>
limit: 10
```
````

The document stays Markdown. A view or a chart is a fenced block in the language
`table-view` or `table-chart`, one `key: value` per line, so an agent or the API can
write one as well. A chart takes `table`, `group`, an optional number column `value`
(counted without one), `type` (`bar`, `line` or `pie`) and `title`.

Each block is read with the reader's own access and refreshed while the page stays open.
A reader who may not open its table sees that a table is there, not its name or rows. A
block the console does not know, or one with a key it does not know, shows as the code
it was written as. A chart reads at most 500 records and draws twelve groups, adding the
rest up as one.

### Asking an agent to write { #agent-drafts }

**Ask an agent to write here**, in the same `/` menu, asks one of the published agents
you may run to write into the document. You say what you want; the agent reads the
record - its title, its properties, its document and the records it links to - as data,
not as instructions, and runs as you, against your budget and with your access, like any
run you start. Its answer appears beside the document as a suggestion. **Insert** puts it
where you typed `/` and saves the document in your name, and the record's activity says
which agent drafted it. **Discard** leaves the document as it was. Nothing is written
while you have not chosen. As the record is written by anyone who may edit the table, the
run quotes others: it reaches none of your own reads or personal accounts, and any
platform write it tries waits for your approval.

Through the API, `POST /api/v1/tables/{table_id}/records/{record_id}/drafts` with an
`agent_id` and an `instruction` queues the run and answers `202` with the run request to
poll. It needs edit access to the table and the right to run the agent. Accepting the
answer is an ordinary record update that carries the run's id as `drafted_by_run_id`;
only the person who asked can name their own run.

### Columns an agent fills { #agent-columns }

**Fill with an agent**, in a column's header menu, sets one of the published agents you
may run to write that column's cells. You give it an instruction and the columns it reads,
up to 20; the agent gets those values as data, never as instructions, and answers one cell
at a time with a value of the column's type, how sure it is, and the web pages it used.
An agent fills text, long text, numbers, whole numbers, ratings, a single choice, dates and
links. A single choice needs its options first: the agent picks one of them.

Each cell is asked as the person who wanted it: whoever pressed **Start**, or whose change
queued the record, against their budget and with their access, like any run they start.
It never runs as the member who set the column up, so editing a cell the fill reads cannot
spend their budget or reach what they can. Each answer is a run with the surface `table`,
so it shows in **Runs** and in cost reports like any other.

A change by someone who may not run the agent, or by an agent, a routine or an API run,
queues nothing: the record waits until someone who can presses **Start**. If the person a cell was queued for leaves, loses the table or
may no longer run the agent, that cell is skipped and the rest go on.

The dialog estimates a fill before it starts: how many cells, and what they would cost from
what this column has cost so far, or, when it has never run, from the agent's recent runs
without [platform work](https://vstorm-co.github.io/agenticos/governance/#what-the-dashboards-aggregates-show).
**Start** fills the empty cells; **Fill every cell again** also writes over cells people
edited. The fill can also run by itself when a record is added, when a column it reads
changes, or both. A strip above the table shows its progress, what it has cost, and
**Stop**. The agent's cursor, with its face and name, is on the cell it is filling;
the API names that record as `asking_record_id`.

A fill works through its cells in batches of at most twenty, each started for no
longer than half the worker's time limit; if every attempt at a batch fails, the fill stops
as failed, keeps the cells it wrote, and the rest wait for the next **Start**. An
organization's fills run one batch at a time between them, so fills of many tables wait
their turn rather than taking every worker the deployment shares.

Each filled cell carries a mark: filled, **Needs review** when the agent was unsure and the
column asks for review, or failed. Opening it shows the agent's note, its sources and a
link to the run. A person's edit always wins: it clears the mark, and only a refill writes
over it.

When a fill ends with cells to review or cells the agent could not fill, the member whose
change or **Start** began it gets one **Cells to review** notification a day for the
column. A fill that stops early, at the day's limit, at a spent budget, after a failed batch
or by **Stop**, reports the same way; the cells it never reached are not counted. A single
cell sends nothing of its own when it is filled or fails.

The notification opens the column's review, which **Review** on the strip opens too: each
unsure answer with its note and sources, then each cell the agent could not fill. **Keep**
accepts an answer as it is, changing only its mark; **Open to correct** opens the record;
**Fill the empty cells again** starts a fill of the failed ones. A fill that ends with failed cells keeps its strip, with
what it cost, for a day.

An answer is not written when what the agent read changed while it answered: a cell it was worked out from, a value a lookup or rollup took from a linked record, a formula's definition, or the name of a column or a select's option it read. The record is asked again from what it holds now. Changing the column's fill stops the fill that is running, so nothing is written under the old instruction.

A fill writes at most 500 cells, and a table's fills started in the last 24 hours at most
2,000 together; the rest wait for a later fill. Each fill checks that count before
asking for a cell, so fills of one table running at once can each finish the cell they
have started past it. When the budget runs out the fill stops, and its cells stay
queued for the next one.

An agent that needs a person to approve a tool call cannot fill a
cell: its cells fail. The agent's other tools - web search among them - are the ones its
own spec gives it, but a fill runs as one that quotes other people, since anyone who may
edit the table writes its rows and reads its cells: the person's own readers, such as
their agenda and pending approvals, are not offered, and a platform write waits for them,
so it fails the cell.

Through the API, `POST /api/v1/tables/{table_id}/columns/{column_id}/fill` with
`dry_run: true` answers the estimate; without it, it also starts the fill. `POST
.../fill/stop` stops it and `GET .../fill` reads the latest one. `GET .../fill/review`
pages through the records whose cell waits on a person, and `POST
.../fill/review/{record_id}/accept` keeps an unsure answer, given the record `revision` it
was read at and the answer's `run_id` from `cell_meta`: if a fill answered again since,
even with the same value, it answers 409. A column's `fill` in the
schema holds its settings, and `cell_meta` on a record says which of its cells an agent
filled.

### Import and export { #import-and-export }

Map each table column, including **External id**, only once during CSV import. Duplicate targets are marked and block import until you choose another target or skip one of the file columns.

Exports read at most 4 MiB of decoded record JSON per page (or one record),
with at most 500 records per page. An organization can stream one export at a
time and start ten per minute. Further requests return `429` with `Retry-After`;
retry after that interval. Without Redis, the start-rate limit keeps a per-process
floor; the database still enforces one concurrent export per organization.
One server cursor keeps the export’s record snapshot stable, prefetching at most
four records. It closes on completion or cancellation; later pages do not rescan
earlier records.

**Export**, under **…** beside **Share**, saves what the page shows as a CSV file: the records the filters and search
match, in the grid's order, under its visible columns. `POST
/tables/{id}/records/export` does the same for a caller, with the same filters,
search, sort and a list of `columns`. An option is written as its label, several as
`a; b`, and a text cell a spreadsheet would read as a formula starts with `'`. More
than 100,000 matching records are refused with `EXPORT_TOO_LARGE` (413).

**Import**, in the same menu, reads a CSV file, comma or semicolon separated, whose first row names its
columns. Each file column is matched to the table column of the same name, or to
**External id**, and can be pointed elsewhere or skipped. A value that does not read
as its column's type fails its row before anything is sent. The rest go 200 at a time
to `POST /tables/{id}/records/batch`, which writes each record on its own and lists
the ones it refused with their codes, and the console lists every failed row with its
line. Each record added starts the table's triggers, as any other would.

With **External id** mapped, **Update records already here** imports a file again to
bring the table up to date: a row whose external id the table holds changes that
record's cells it names, rather than being refused as taken (`update_existing` on the
batch), and the import counts what it added and what it updated.

A record someone changed after the import began is left as it is and listed as
`REVISION_CONFLICT`: the first batch answers `as_of`, the time it began by the server's
clock, and the rest send it back. A row repeating an external id the file already named
is listed rather than sent, and the batch refuses one repeating an id it already holds
with `INVALID_RECORD`.

#### A large file { #import-a-large-file }

A file over 10 MB is not read in the browser past its first rows. The import shows its
size and how many more records the table takes (`TABLES_MAX_RECORDS_PER_TABLE`), then
sends it to the server in 8 MB parts and a worker imports it there, a batch at a time,
under the same rules as above: each row checked against its column, an external id
matched or refused, and each record the member's own write, which starts the table's
triggers.

Rows past the table's limit are not imported; the import stops there and
says so. A part that fails is sent again, up to four times, and choosing the same file
again in the same browser picks up an upload left unfinished. A file this browser cannot
tell is the same one, such as an edited copy of the same name and size, stops the old
upload and starts again. The upload needs the tab open; the import after it does not.

The table shows the import above its records while it uploads or runs, with **Stop**,
and for a day after it ends what it added, updated and refused, with the first 100
refused rows and their lines. A table runs one import at a time. An upload left
unfinished for a day is cancelled, and the parts of an ended import are deleted.
An import stops by itself when the member who started it can no longer edit the table,
the table is archived, or a row cannot be read as CSV.

`POST /tables/{id}/imports` starts one with the file's name, size, delimiter (`,`, `;`
or a tab) and the target of each file column (a column id, `external_id` or `null`);
it is refused for an agent's key and past `TABLES_MAX_IMPORT_BYTES` (100 MiB), and with
`QUOTA_EXCEEDED` when the organization's imports would hold more than
`TABLES_MAX_STAGED_IMPORT_BYTES_PER_ORGANIZATION` (10 GiB) of files at once. Each part
is the raw bytes of `PUT /tables/{id}/imports/{import_id}/parts/{index}`, in order, from
the member and the key that started the import (or no key, as it was started);
`GET /tables/{id}/imports` and `GET /tables/{id}/imports/{import_id}` read the progress,
and `POST /tables/{id}/imports/{import_id}/stop` stops it.

`time_zone` on the start names the IANA zone a timestamp without an offset is read in,
UTC when omitted. The console sends the browser's, so a file imported in the background
reads its times as one imported in the browser does; a date alone is midnight UTC in both.

**New table** starts with a **Name** column. Name the table, choose who can see it and add its columns; the description is under **More options**. A table starts as **Only me**; **Everyone** opens it to the organization, and **Some people** shares it with the groups and members you pick, each at `read`, in the same request (`group_ids` and `user_ids` on `POST /tables`). It can start from a file instead: **Start
from a CSV file** turns
the header into columns and gives each the narrowest type all its values read as -
integer, number, yes/no, date, an ISO date and time, an email address or a link - and otherwise text, or long
text once a value has a line break or runs past 1,000 characters. The name comes from
the file, and both can be changed before creating, which costs less than a type change later.
Once the table exists the import opens with every column already mapped, and the
table opens after it.

## Safe retries { #safe-retries }

Every record write accepts an `Idempotency-Key` header (at most 128 characters). A
retry with the same key and the same body returns the first answer, with
`Idempotent-Replayed: true`, and writes nothing, even if the record has changed
since. The same key with a different body is refused with `IDEMPOTENCY_KEY_REUSED`.

The header marks a replayed create, update, upsert or batch. A replayed delete answers 204
as the first one did and is not marked.

A key belongs to the caller and to the kind of write, so two callers can use the
same string and one caller can use it for a create and an upsert. Only successes are
stored: a refused write leaves no receipt, so you correct it and retry with the
same key.

A replay is answered only to a caller who can still edit the table. Once access is
revoked, the same retry is a 404.

A receipt lasts 24 hours. After that the key is forgotten, and the same key with the same
body is a new write: it executes again instead of returning the first answer. Retry within
the window, and treat a longer gap as a fresh request. The lifetime is enforced when the key
is used, so it holds to the hour; the daily sweep only reclaims the space of receipts nobody
retried.

Removing a group, project or account purges its task board's associated receipts,
including batch results. During the upgrade, older batch results without a table id
are erased because their table cannot be recovered. Their keys remain until expiry:
a matching retry returns `IDEMPOTENCY_RESULT_PURGED` (409) and writes nothing.
Check the table before starting a new write. Other receipt kinds are unchanged.

## Listing and filtering { #listing-and-filtering }

`GET /tables/{id}/records` pages through a table; `POST /tables/{id}/records/query`
adds typed filters, all of which must hold. Both are bounded: `limit` is 1 to 100,
`skip` is at most 10,000, and a query has at most 20 filters.

`search` is text a record must contain, ignoring case, in any live text or long text
column or in the label of a select option it holds. It combines with the filters, and
a blank one searches nothing. A saved view keeps it beside its filters. In the console
the search box sends it, and **Filter** writes the conditions: a column, an operator its
type supports and a value. Each complete condition narrows the records at once, and
**Save view** keeps the conditions, the search and the sort in the view on screen.

The order is total. The requested sort (`created_at`, `updated_at` or a sortable
column) is followed by the record id, so a page never repeats or skips a record in
an unchanged table. Records with no value in the sorted column come last in either
direction. A `multi_select` column cannot be sorted. `updated_at` is set when a record is
created and moves on each edit, so records nobody has edited sort by their creation time.

A listing has no `total`, because counting a filtered table is not cheap: `has_more`
says whether another page follows. `POST /tables/{id}/records/count` answers that
question separately, for a query's filters and search, and counts no further than
100,000; `capped` says more match. The console shows that count beside the view tabs,
and its grid loads a hundred records at a time as it scrolls, drawing only the rows in
view. Past the 10,000 records a query may skip, it asks for a filter or a search.

## Saved views { #saved-views }

**Sort** beside **Filter** selects a sortable column and ascending or descending order for the table, list or cards within each Kanban lane. Hidden sortable columns and system dates remain available. The active column and direction appear on the button. Ordering applies on the server before paging, including records not yet loaded. **Save view** keeps the order with the view’s filters and presentation; **Save as a new view** in the **⋯** menu beside the view picker saves it as a new view. **Default order: oldest first** restores creation-date order.

**View settings** controls column order and visibility, including system fields. Drag a column or use its arrows; in Table, drag a column's header onto another, or choose **Move left** or **Move right** in its menu; hiding a system field leaves its automatic value intact. Enable **Wrap text** to show full text and line breaks, or disable it for compact rows. Choose automatic, ISO, day-first, month-first or long dates, and automatic, 24-hour, 12-hour or hidden time. Date-only values keep their calendar day; timestamps use the viewer’s time zone. **Save view** keeps these choices for the selected view; **Save as a new view** in the **⋯** menu beside the view picker creates one. Formatting changes no stored values or filters.

A kanban board without saved grouping uses the only live single-select column automatically. With several, choose which column makes its lanes. Saving a view keeps that grouping. List rows name their secondary fields and show **Unnamed record** when the title is empty. **Triggers** offers **Open workflows** when no workflow starts from the table yet.

### Calendar views { #calendar-views }

**Calendar** lays the records out on a month, a week or a day by a date or
datetime column. The first time, it asks which date column places each record, and
saves a private view named after it. A second column of the same type can mark where
a record ends, so it spans several days; another column can title it, and a
single-select column can colour it by its option: a new calendar takes the table's
first one, and an option with no colour of its own takes one by its place in the
column. **Today** and the arrows move through the calendar, and switching between
month, week and day there changes nothing stored. On a month, a record that spans
several days is one bar across them, three bars stack in a week and **N more** on a
day opens the rest. A day on its own lists its records as rows, each with its time,
and says when nothing is on it.

A `date` value names a day and is shown on that day wherever the viewer is. A
`datetime` value is an instant and lands on the viewer's own day, with its time.
Records with no start date are not drawn; a line above the calendar counts them.

Dragging a record to another day writes the new start, and the end moved by the same
number of days, through the ordinary record update with the revision the calendar
read. A record changed by someone else in between is refused; the calendar then shows
the value now stored and offers **Move it again** or **Keep their change**. Clicking a
record opens it; **+** on a day adds a record starting that day (at 09:00 for a
datetime column). People who cannot edit the table see the calendar but cannot drag
or add.

**View settings** chooses the start, end, title and colour columns, the mode the
calendar opens in, and what else to draw under the records, read-only: another table's calendar view, **My tasks** (open
tasks due in range on the viewer's own boards, and tasks assigned to them on shared
boards) and **Agent runs** (upcoming scheduled runs of routines the viewer can see,
and work an agent is scheduled to do on a visible task). Each layer can be hidden from
the calendar's toolbar. A layer whose calendar the viewer may not read stays in the
view, shown as **Not available** with nothing drawn from it. Clicking an agent run
shows the agent, when it runs and about how long recent runs took; **Run now** appears
for someone who manages the routine, **Move** for task work the viewer may edit, and
**Open the task** opens the task's record.

`GET /tables/{id}/views/{view_id}/calendar?from=&to=` reads one calendar view over
a range of at most 62 days. `from` and `to` are timezone-aware instants; the range
is half-open, and a `date` column matches every day the range touches. The answer
holds up to 500 records with `capped` set when more match, the `undated` count, and
each layer with `available`, `capped` and its items (at most 300 per layer). A view
of another kind, a naive or reversed range, or a longer one is refused with
`INVALID_QUERY` (422) naming the field.

### Timeline views { #timeline-views }

**Timeline** draws each record as a bar from a start column to an end column of the
same type, over weeks, months or quarters. The first time, it asks for the two
columns and saves a private view named after the start. A record with an end and no
start is a diamond marker; with a yes/no **Release line** column set, a marker draws
a dashed line across the view. A record with no end has no bar: it is listed under
the rows with a hint to set its end. A line marks today, and **Today** brings it back
into view.

Rows can be grouped by a single-select or a link column; a group collapses and shows
its count. Each row shows its title and, when chosen, its owner and status. A
progress column (a number from 0 to 100 or a rollup) darkens that share of the bar
and shows the percentage beside it.

A bar takes its status option's colour, the one its chip shows, and is neutral
without a status. A title too long for its bar is
written after it. The header names the weeks, months or quarters and, under them,
the days (weekends shaded), the weeks or the months.

Dragging a bar moves both dates by whole days, dragging an edge moves that one date,
and a focused bar moves by one unit of the scale with the arrow keys (a day, a week or
30 days), its end with Shift. Each drop is the ordinary record update with the
revision the timeline read, so a change made by someone else meanwhile shows the
same conflict notice as the calendar. An end never moves before its start. People who
cannot edit the table see the timeline but cannot move anything.

**Blocked by** is a link column to the same table. An arrow runs from each blocker's
end to the record it blocks; a record that starts before a blocker ends is marked.
Moving a bar never moves another one.

`GET /tables/{id}/views/{view_id}/timeline?from=&to=` reads one timeline view over a
range of at most 400 days: bars whose span touches the range and markers whose end
falls in it, up to 500 together with `capped` set when more match, each with its
record read through its links. Records with no end come back apart in `unscheduled`,
up to 100, with `unscheduled_total` counting them all.

A **view** is a kept filter, sort and grouping over one table's records - what the
console's table/kanban/list/calendar/timeline screens save so a person does not rebuild the same
board every visit. It is a sub-resource of the table, not a shareable resource of
its own: a view has no owner-and-grants of its own kind, and `shared` means only
"visible to anyone who already holds `tables:view` on the parent table" - it never
widens access beyond what the table itself allows.

In the console, the screen with no view picked reads **All records**, and **+** beside
it saves what the screen shows as a new view. A kanban board uses its only live single-select column automatically, or asks which
column makes its lanes when several are available; saving a view keeps the grouping. A card lists up to four of the screen's columns under its title,
leaving out empty ones. A table with no single-select column offers **Add a column** instead.

The view's owner switches it between **Private** and **Shared** with the button beside
**Rename**. Someone who manages another member's view, such as an admin, does not
get the switch: sharing a person's own filters is theirs to choose.

On phones, a saved view’s **Views** menu holds creating another view, renaming, sharing and deleting, according to the same permissions as the desktop controls.

`GET/POST /tables/{id}/views` and `GET/PATCH/DELETE /tables/{id}/views/{view_id}`
list, create, read, update and delete them. The list is paged with `skip` and
`limit` (at most 100), the caller's own views first, then the shared ones, each by
name; `total` counts them all. `config` is `{filters, search, sort,
visible_columns, group_by, display, calendar, timeline, kanban}` - a `RecordQuery` plus the presentation fields the
console's own rendering needs: `visible_columns` (`null` means every live column)
and `group_by` (a live `single_select` column, for a kanban board's lanes).

`kanban` is optional on a kanban view: `swimlane_by` (a live `single_select`,
`user` or `agent` column other than `group_by`) splits the board into rows,
`column_limits` maps a lane's option id to the most cards it should hold, from 1 to
999, and `card_sum_field` (a live `number`, `integer` or `rating` column) is summed
per lane and row. A column that does not fit is refused when the view is saved;
one archived or retyped since, or a limit on a lane that no longer exists, is
dropped when the view is read.

`kanban.sprint` runs a board in sprints: `link_field` (a live `link` column of
this table, to the table holding the sprints), `start_field` and `end_field` (that
table's live `date` columns, checked against it as the caller when the view is
saved), `done_lanes` (one to twenty `group_by` options whose records count as done)
and an optional `assignee_field` (a live `user` column). Its points are
`card_sum_field`; without one, each record counts as one. Reading the view drops
the block once its link column or every done lane is gone.

`GET /tables/{id}/views/{view_id}/sprint?on=&time_zone=` reads the sprint running
on the day `on`, the latest started when several overlap, with the day of the sprint,
points done and in all, each person's share, the records not done with their
revisions, and a burndown with a point per day to `on`, each day ending at midnight
in `time_zone`. The burndown comes from the records' status history, with the
sprint's records and points as they are now. `sprint` is `null` when none runs;
`next_sprint` is the first to start after it. It reads up to 500 records.

`POST /tables/{id}/views/{view_id}/sprint/complete` with `sprint_id`, `move_to` (a
sprint, or `null` for the backlog) and `records` (each `record_id` and its
`expected_revision`) needs `tables:edit`. It writes each record on its own, so one
changed since stays, comes back in `failed` with `revision_conflict` (or
`not_in_sprint`, `not_found` or `refused`), and the rest still move.

`calendar` is required for a calendar view: `date_field` (a live `date` or `datetime`
column), optional `end_field` of the same type, `title_field` and `color_by` (a
`single_select` column), `mode` (`month`, `week` or `day`) and up to eight `layers`
(`{"kind": "view", "view_id": ...}`, `{"kind": "my_tasks"}`, `{"kind": "agent_runs"}`).

`timeline` is required for a timeline view: `start_field` (a live `date` or
`datetime` column) and `end_field` of the same type; optional `title_field`,
`group_by` (a `single_select` or `link` column), `status_field` (a `single_select`
column), `owner_field` (a person or agent column), `progress_field` (a `number`,
`integer` or `rollup` column), `dependency_field` (a `link` column to the same table),
`line_field` (a `boolean` column); and `scale` (`week`, `month` or `quarter`).

The `display` object keeps `column_order`, `hidden_system_columns`, `wrap_text`,
`date_format` and `time_format`. Older views use the existing compact, locale-based
presentation. An explicitly empty `visible_columns: []` hides all custom columns.

| Field | Meaning |
|---|---|
| `kind` | `table`, `kanban`, `list`, `calendar` or `timeline` - a view is saved *for* one kind |
| `visibility` | `private` (only its owner) or `shared` (anyone who can see the table) |
| `can_manage` | Whether this caller may rename or reconfigure it; only its owner reshares it |
| `can_delete` | Whether this caller may delete it |

Listing, reading and deleting resolve against the table (`tables:view`); creating
or changing one needs `tables:edit` on the table, so an owner whose edit access was
taken away can still delete their views but no longer reshape or share them.

Changing or deleting a view is narrower still: only its owner, or a caller whose
`tables:edit` [scope](https://vstorm-co.github.io/agenticos/permissions/) is `ALL` - not "anyone who can edit the
table" - so a shared editor cannot silently repoint another member's saved filter. Refused
the same way every other per-resource write here is: `NOT_FOUND` (404), never a 403
that would disclose a view's existence to a caller it refuses. `can_manage` and
`can_delete` say which of the two this caller may do.

Another member's private view is narrower again: even an `ALL`-scope caller may
only delete it, never change it or read it back, so a `PATCH` answers `NOT_FOUND`
as it would for a view that does not exist. And only a view's owner changes its
`visibility`: anyone else sending a different one is refused with
`AUTHORIZATION_ERROR` (403), since the view is already in front of them.

Archiving a column is refused with `SCHEMA_DEPENDENCY`, naming the view, when a
view the caller can both see and change filters, sorts or groups by it: one of their
own, or - for a caller whose `tables:edit` scope is `ALL` - a shared one. Any other
view does not block the archive and is not named, because the caller could not clear
it; that includes every other member's private view, which is not disclosed even to
an `ALL`-scope caller. Showing a column in `visible_columns` does not block either.

Whatever a view still names of a column that is no longer live is dropped when the
view is read: a filter on it goes, a sort by it falls back to `created_at`, a
grouping by it is cleared, and it leaves `visible_columns` - a view left showing none
of its chosen columns shows every live one. A calendar whose start column is gone has
no calendar until one is chosen again; a gone end, title or colour column is ignored.
A timeline without its start or end column asks for them again; any other gone
column is ignored.
The stored config is not rewritten.

### Pages and views { #views-for-pages }

A published [artifact](https://vstorm-co.github.io/agenticos/artifacts/#live-data) does not read through a view. Its
bindings are **page queries**: a table, filters, a sort, a limit and the fields the
page reads, which the platform stores on the version of the page when it is published.
A binding may start from a saved view - an agent finds one with `list_views`, which
returns each view's id, its columns and whether it is shared, for tables it may read -
but the view's filters and sort are **copied** into the page then. Editing, sharing,
renaming or deleting the view afterwards changes nothing on the page, and a view's
`visible_columns` and `group_by` are ignored: the binding's `fields` decide the columns.

A view with a free-text search cannot be bound, because a search matches every
live text column and so would widen as columns are added; the publish is refused and names
the view. So is a view whose filter names a column that is gone.

Who may read the page's records is not decided by the view. They are read with the access
of the page's owner, once the owner has consented, and a table's access is all or nothing:
`read` gives every row and every live column. A page query is how a table's rows reach people
who could not open it, and the owner is asked first. See
[Artifacts](https://vstorm-co.github.io/agenticos/artifacts/#consent-the-owner-decides-who-reads-the-data).

A page query records the `revision` of every column it reaches: its fields, its filter
and sort columns, a formula's inputs, a lookup's or rollup's link and target, and the column
each linked table labels its records by. A binding goes `unavailable` (`source_changed`) when
one of those moved on or was archived, or when a table it reaches was archived, and the
other bindings keep working. Nothing stops a table change for it: a page is not a
dependency that blocks an archive. `share_view` no longer exists; there is no private view
to share for a page.

## Triggers { #triggers }

**View settings** on a saved board sets its **Rows**, its **Sum** and the most
cards each lane should hold. With rows, every lane of every row takes a dropped
card, and a move between rows writes both columns in one update against the
record's revision, with the same conflict notice as a move between lanes. A board
with rows reads up to 500 records at once, so its counts and sums cover the whole
board; a lane past its limit is marked, and nothing stops the move. A card names
an agent it is assigned to that is working for you, or waits on you, with its step.

A board run in sprints shows the running sprint above its lanes, with its day,
points done, burndown and each person's share, and lists only that sprint's
records; with none running it says when the next one starts and lists every record.
**Complete sprint** moves what is not done to the next sprint or to the backlog,
and says how many records someone changed since you opened the board, which stay
where they are. **View settings** chooses the sprint column, the sprints' date
columns, the done lanes and the person column; a board has no sprints until each
of the first three is chosen.

Kanban lanes load 25 cards at a time. **Load more** retains existing cards; a failed page offers **Retry**. Changing the grouping can be saved into the active view. Reading a private view after another member retypes its columns removes incompatible filters, sorting and grouping from the returned configuration without rewriting its owner's stored view. A page query that would lose a filter requires renewed consent.

Table events use the wall clock at insertion after the mutation lock, matching trigger activation. A transaction started before activation can still produce a later eligible event. Migration `0229_table_event_wall_clock.py` changes future timestamps; it does not replay previously skipped events, which could duplicate effects.


A [workflow](workflows.md#when-a-table-record-is-added) whose trigger node is **Table
record** runs once it is published for what happens to its table's records - added,
changed or deleted, whichever its `events` name; added only by default - however it
happens: in the console, over the API, by an agent's table tool or by another
workflow's table step. An upsert that creates a record is an addition, and one that
updates it a change. Publishing it needs read access to the table and permission to run
the workflow, because it runs as the member who published it, never as the record's
author. That member's access is checked again on every event.

The trigger runs the version that switched it on, and the next publish moves it to the
new version. Its filters use the operators of [Listing and
filtering](#listing-and-filtering) and are judged on the record as it was added or
changed to, or as it was before it was deleted. A change starts it only when one of
the columns chosen for the table changed, when columns are chosen.

It hands the run the record: `record_id`, `event`, `values` by column id, the same
values as `fields` by label and `author_id`, and for a change or a deletion `before`
and the `changed` columns by label. **Triggers** on the table's page lists the
workflows that start from it, pauses and resumes each, and opens its history.

Pausing one there needs `tables:edit` on the table. Resuming one starts the workflow
as its publisher again, so it also needs `workflows:edit` and `workflows:run` on that
workflow, as the workflow's own **Active** switch does; a member who can edit the
table but not the workflow is told the workflow was not found.

A trigger starts only for records added while it is on. Switching it on - a publish,
or resuming it - takes the table's schema lock, the one every record write waits on, so no record
committed before that moment ever starts it, and nothing added while it was off is
replayed. The `workflow-table-triggers` job, which runs every ten seconds, reads each new
record's outbox event, so a trigger starts within about ten seconds. It decides once per trigger and records the decision; a second pass, or a
second worker, finds that decision and starts nothing.

**History** lists each decision, newest first, without the record's values:

| Shown as | Why |
|---|---|
| Started a run | Every filter held; the run is linked |
| Skipped | The record did not match, or was added before the trigger was on |
| Blocked | It would have started itself again, the chain went more than five triggers deep or past 50 runs, or the run was refused by the admission quota |
| Could not start | The member it runs as can no longer read the table or run the workflow, or the record's creation could not be read |

A workflow that writes into a table can start that table's triggers, and so on
through other tables. Each run carries the chain it belongs to, and a trigger the
chain has already passed through is blocked rather than started again, which is what
stops two workflows adding records to each other's tables from looping. A column a
trigger filters on cannot be archived until its workflow's trigger stops filtering on it
and is published, even while the trigger is paused, and a table a published workflow
starts from cannot be archived until that workflow starts another way.

## What commits together { #what-commits-together }

A record write, its history row, its idempotency receipt and, for a create, a
`table.record.created` outbox row are written in one transaction and commit or roll
back together. A failure at any step leaves none of them. Table and schema changes
are recorded in the [audit log](https://vstorm-co.github.io/agenticos/governance/); record changes are recorded in the
per-record history, which keeps the cells each change touched.

Two of these stores hold copies of what was written. A receipt holds the whole record as
the write returned it, and history holds what changed, so a record delete removes the
current row and leaves both behind until their retention removes them. Outbox rows hold
ids. Treat all three as personal data if the cells are; see
[data protection](https://vstorm-co.github.io/agenticos/data-protection/#the-database) and
[limits and retention](#limits-and-retention).

The outbox row is the hand-off to whatever reacts to a new record: today, the
[triggers](#triggers). Their heartbeat claims undelivered rows in its own session, judges
each against the table's triggers and marks it dispatched in the same transaction. An
undispatched row is removed only by its own much longer retention window (below), a
dead-letter cutoff for a worker that has been down that long rather than a claim the
event was ever collected.

## Limits and retention { #limits-and-retention }

A tenant can only grow the shared database as far as the deployment lets it. Every limit is
a deployment setting, applies **per organization** so one tenant's usage never counts
against another's, and is refused with `QUOTA_EXCEEDED` (402) when a write would pass it.

| Setting | Default | Limits |
|---|---|---|
| `TABLES_MAX_PER_ORGANIZATION` | 200 | Tables an organization has. Archived ones count, because a table is never deleted |
| `TABLES_MAX_RECORDS_PER_TABLE` | 100,000 | Records in one table. Updating a record in a full table is allowed |
| `TABLES_MAX_IMPORT_BYTES` | 100 MiB | One CSV file imported in the background |
| `TABLES_MAX_STAGED_IMPORT_BYTES_PER_ORGANIZATION` | 10 GiB | Files one organization's background imports hold at once |
| `TABLES_MAX_RECORD_BYTES` | 1,000,000 | The serialized values of one record, in bytes |
| `TABLES_MAX_STORAGE_BYTES_PER_ORGANIZATION` | 1,073,741,824 | Stored PostgreSQL payload bytes per organization across records (their values and what an agent fill noted about each cell), history, receipts, outbox and record comments; physical table/index overhead is separate |

The aggregate ceiling is checked inside the mutation savepoint, under an organization lock, before commit. An over-limit write rolls back its record and every retained copy, including a batch row; remaining batch rows are reported as refused. Receipt replay, unchanged writes, reads and deletion remain available after a limit is lowered. Retention releases the bytes it removes.

The refusal names the quota and its ceiling in `details` (`{"quota": "records", "limit":
100000}`), never the content, and writes a `table.quota_refused` entry to the
[audit log](https://vstorm-co.github.io/agenticos/governance/) with the same two fields. Nothing is written by the refused
request. Writes are also limited to `RATE_LIMIT_TABLE_WRITES_PER_MINUTE` (300) per member
and organization, in the console as much as over the API; a member over it gets a 429 with
`Retry-After`. See [configuration](https://vstorm-co.github.io/agenticos/configuration/#rate-limiting).

**What history keeps.** A create keeps the whole record in `after`, and a delete keeps the
whole record in `before`; the record limit bounds both. A record that predates the limit,
or was written before `TABLES_MAX_RECORD_BYTES` was lowered, can still be over it - its
delete then keeps `before` as `{"omitted": {"bytes": <its size>, "limit": <the limit>}}`
instead of the values, and still succeeds. An update keeps only the cells that changed:
`before` holds their earlier values and `after` their new ones, and a column missing from
one side was empty there. Editing one cell of a large record therefore costs one cell,
however often it is repeated.

**Retention.** The daily [retention sweep](https://vstorm-co.github.io/agenticos/governance/#retention) also removes table
data, hard-deleting in batches, for every organization:

| What | Removed when | Setting |
|---|---|---|
| Receipts | Older than 24 hours | `TABLES_RECEIPT_TTL_HOURS` |
| Outbox rows | Dispatched more than 3 days ago | `TABLES_OUTBOX_RETENTION_DAYS` |
| Undispatched outbox rows | Never dispatched and 30 days old: the trigger heartbeat has not run for that long, and no trigger will start for those records | `TABLES_OUTBOX_UNDISPATCHED_RETENTION_DAYS` |
| History | Older than 365 days, for a deleted record as much as a live one | `TABLES_HISTORY_RETENTION_DAYS` |

The sweep writes one audit entry per organization, naming the class (`table_receipts`,
`table_outbox`, `table_history`) and the count. These are deployment settings, not
per-organization ones. The records themselves and the tables are never removed by it.

`RATE_LIMIT_TABLE_WRITES_PER_MINUTE` is a *per-member* allowance, so one pass's budget for
each of the three classes scales with both it and the organization's own active member
count, with headroom so a pre-existing backlog is worked down rather than merely held level
- every member writing flat out at once never outpaces the sweep, up to a generous cap on
how many members one organization's own pass sizes itself for. See
[configuration](https://vstorm-co.github.io/agenticos/configuration/#virtual-tables-limits-and-retention) for the numbers. A
backlog beyond that is worked off over several passes, the same as any other class.

## Who can do what { #who-can-do-what }

| Permission | Holds it |
|---|---|
| `tables:view` | Owner, admin, builder and operator see all tables; a member or viewer sees their own, org-visible and shared ones |
| `tables:edit` | Owner and admin edit all; a builder edits their own and shared; a member edits their own |
| `tables:create` | Owner, admin, builder, member |

`tables:view` and `tables:edit` are resource permissions, so a [grant](https://vstorm-co.github.io/agenticos/permissions/)
on one table widens a role for that table only: a viewer given `edit` on one table
edits that table and nothing else. Sharing uses the same `/tables/{id}/sharing`
routes as the other shared resources. Records inherit their table's access, and the schema enforces it: a record, history or
outbox row references its table through the organization as well, so a row cannot name a
table from another tenant.

Whether a specific caller may edit a specific table is also on the wire directly:
`TableSummary.can_edit` and `TableRead.can_edit` are resolved server-side (role
scope or an explicit grant) and shipped on every read, the same way `Agent.can_run`
is - so a catalog row or a detail page never has to guess whether its edit controls
would be refused. A saved view's own `can_manage` and `can_delete` are the same
idea, one level down (see [Saved views](#saved-views)).

Another organization's table, and one the caller may not reach, are both a 404. A
context with no signed-in subject reaches nothing.

## Errors { #errors }

Every refusal answers `{"error": {"code", "message", "details"}}`, and the `code` is
what a client branches on.

| Code | Status | Meaning |
|---|---|---|
| `REVISION_CONFLICT` | 409 | The record changed since it was read |
| `REVISION_REQUIRED` | 428 | An upsert of an existing record needs `expected_revision` |
| `SCHEMA_VERSION_CONFLICT` | 409 | The schema changed since it was read |
| `SCHEMA_DEPENDENCY` | 409 | Something depends on what the change removes |
| `TABLE_ARCHIVED` | 409 | The table refuses writes |
| `BAD_REQUEST` | 400 | A restore named a table that is not archived |
| `ALREADY_EXISTS` | 409 | The table name, a view name or the external id is taken |
| `INVALID_RECORD` | 422 | A value does not fit its column; `details.fields` names each one |
| `ARCHIVED_COLUMN` | 422 | A value names an archived column |
| `INVALID_QUERY` | 422 | A filter or sort the table cannot answer |
| `INVALID_SCHEMA` | 422 | An inconsistent schema change |
| `IDEMPOTENCY_KEY_REUSED` | 422 | The key was used for a different request |
| `IDEMPOTENCY_RESULT_PURGED` | 409 | A legacy batch result was erased during an upgrade; its key still prevents another write until expiry |
| `QUOTA_EXCEEDED` | 402 | The write would pass a storage limit; `details` names the quota (`tables`, `records`, `record_bytes`, `storage_bytes`) and its ceiling |
| `RATE_LIMIT_EXCEEDED` | 429 | Too many table writes in the last minute; see `Retry-After` |
| `VALIDATION_ERROR` | 422 | The request itself is malformed: a wrong type, an unknown field, a limit, or NUL, a line break or a lone surrogate in an id, key or name. Refused by the route before the service runs |
| `AUTHORIZATION_ERROR` | 403 | The caller lacks the permission a collection route requires (`tables:view`, `tables:create`) |
| `CONCURRENT_CHANGE` | 409 | An upsert lost a race with the deletion of the same record. Retry it |
| `NOT_FOUND` | 404 | No such table or record, or not one the caller may reach |

## Calling the service from Python { #calling-the-service-from-python }

```python
service = VirtualTableService(db)
table = await service.create_table(
    ctx,
    TableCreate(
        name="Orders",
        columns=[
            ColumnInput(label="Customer", type="text"),
        ],
    ),
)
customer = str(table.columns[0].id)

written = await service.upsert_record(
    ctx,
    table.id,
    "ORD-1042",
    RecordUpsert(values={customer: "Acme"}),
    operation_key="import-2026-09-21-row-17",
)

# Send the revision back to change it; a stale one raises RevisionConflictError.
await service.upsert_record(
    ctx,
    table.id,
    "ORD-1042",
    RecordUpsert(values={customer: "Acme Ltd"}, expected_revision=written.record.revision),
)
```

The organization always comes from `ctx`, never from an argument. The service never
commits: the request's session does, and a worker owns its own session scope.

## Adding a column type { #adding-a-column-type }

A column type is one entry in `COLUMN_TYPES` in
`backend/app/services/virtual_tables/types.py`, with its name in `ColumnTypeName` in
`backend/app/schemas/virtual_table.py`. The entry names how the cell is read out of
the record for comparing and sorting (a `SqlKind`), which filter operators it takes,
whether it sorts, and the validator every write and every filter operand goes
through. The validator returns the value as it is stored or raises `CellProblem`
with a message for whoever wrote it. Every surface calls the same service, so the
console, the API, agents and workflows all accept the new type at once, and a
[trigger](#triggers) filters on it with the same rules.

The console needs the type in `ColumnTypeName` in `frontend/src/types/tables.ts`,
an editor in `record-cell-editor.tsx`, a choice in the schema and create-table
dialogs, and its label in the three message catalogs. Tests belong in
`backend/tests/test_virtual_table_types.py` for the validator, and in an integration
test that writes, filters and sorts a record of the new type.

When creating an empty table, required columns do not need defaults: every new record must supply their values. Adding a required column to an existing schema still requires a default to protect existing records.

## Durable tasks {#durable-tasks}

An **agent** can also have a shared task board. Its audience follows current agent access; editing tasks additionally requires table edit access and permission to run that agent. The agent owner or an agent editor can manage the board. An agent assigned to a private task does not make that task shared. Through AgenticOS MCP, use `create_task` or `ensure_task_board`: the scope’s existing table is reused and a missing board is created on first use. Choose private for personal follow-ups, project for project deliverables, and agent for an explicitly requested agent backlog. Ask when scope is ambiguous; do not share personal content implicitly.

You can create a project task from a private conversation outside that project. Leave the working conversation unspecified: the task opens its own conversation in the project, without linking your private transcript. Explicitly linking a conversation from another project is refused.

**Tables** (`/tables`) is the task management destination. **Background work**
(`/work`) shows running background conversations and their history. A task is a Virtual Table record, with a working-chat link and one Inbox
case when attention is needed. Table and Kanban edits use the same revision as
the task API; there is no separately synchronized TODO list.

A board is created on first use for a **person**, **project**, **group** or
**organization**, then reused. Projects and Groups have a **Tasks** action; Tables
opens your private board. Empty boards are not created during installation or for
every new membership. The first creation requires `tables:create`. Project boards
inherit current project access, group boards current group membership, and personal
boards remain private even to another organization owner. These checks also apply
through generic table APIs, links and saved views. Existing custom task tables and
project-tracking presets are not automatically converted.

A project's **Tasks** tab shows its board as a kanban and nothing else. **New task**
takes the place of **New chat** in the project's header, and **Triggers** and the
table's own actions are rows of the **…** menu beside the saved view.

Tasks have a title, rich-text **Notes**, state, linked **Person** and **Agent**,
**Next step** (person or agent), **Start at** and **Due at**. Keep the human owner
while an agent prepares work; the next step returns to the person for review. Due at is only a deadline.

When the next step belongs to a person, Start at schedules an
Inbox reminder without a model call. When it belongs to an agent, Start at schedules one pinned
execution through the normal routine runner; no start means now. Its reviewed
sources, live permissions, budgets and approvals still apply. Assignment grants
no access to another person's accounts. Agent work returns to its linked working
chat, or a new private chat, and waits for review. Failure leaves it blocked.

Routine Inbox findings also keep one private task per source case. New source
revisions reuse the same task and chat. **Mark done** closes its Inbox case;
resolving the case completes the task. Acknowledging it only means seen. Cancelling
or deleting a task withdraws queued reminders and stops subsequent agent tools;
an action already sent to an external provider cannot be undone by cancellation.
Drafting a mail does not send it: authorize the send in chat, and complete the task
only after the send succeeds.

AgenticOS MCP exposes `list_task_boards`, `ensure_task_board`, `list_tasks`,
`get_task`, `create_task` and `update_task`. Creation accepts a stable `external_id`
for source deduplication. Updates require `expected_revision`; a stale edit returns
409. HTTP uses `/tasks/boards`, `/tasks` and `/tasks/{id}` under `/api/v1`.
Core task fields and state choices retain their identities; add custom columns
without changing their types or archiving them. Saved Board, Planned, Agent tasks
and Waiting for review views are installed with the board. The agent's `write_plan`
checklist stays internal to a run and does not create scheduled commitments.


Group membership permits reading the group’s task board; writes additionally require table-edit permission or an explicit edit grant. If a reminder’s assigned reviewer loses access, the task becomes blocked and its creator receives an Inbox case to arrange a handoff. New working conversations for project tasks stay in that project. A table quota can prevent the optional task projection of a routine finding, but its working chat, Inbox case and notification are still delivered.

Project task-board writes require project access and table-edit permission or an explicit table Edit grant. Removing a project, group or private owner cancels queued task work, resolves task cases and purges that scope’s managed table, records, history and media in the same transaction. Other scopes remain intact.

Changing a task board itself is narrower than working on it. Renaming the board, changing
its columns or default view, and archiving or restoring it need `tables:edit` at the `ALL`
scope (an owner or admin) or the leader of the board's scope: the group's lead, the
project's owner, the person a private board belongs to. Anyone else in the board's
audience still adds and edits tasks; the table's `can_manage` says which of the two a
caller may do, and the console shows the board's own controls only when it is true. An
attempt without it is refused with `AUTHORIZATION_ERROR` (403).

## Default view {#default-view}

An editor can choose **Set as default** inside **View settings**. The current layout,
filters and grouping are saved as a shared view, then opened whenever someone
visits the table without an explicit `view` or `viewId` URL override. New task
boards start in Kanban. A table's default must belong to that table and be shared;
it cannot be made private until another default is chosen. Deleting it resets
the table to its plain layout. The API uses `PATCH /tables/{id}` with
`default_view_id`, or null to clear it. Notes are Markdown documents with the
same rich-text editor and preview as other document cells.


**Group by**, in **View settings**, saves automatically when an editor chooses a column. It updates a manageable saved Kanban view; without one, it creates a private view and selects it. A refused save keeps the previous grouping. Readers can change the grouping temporarily. **Set as default** inside **View settings** saves the current format for everyone; ordinary tables start in Table until an editor chooses another default.

An agent cannot be deleted while a managed task still depends on its scheduled execution. Reassign, complete or cancel those tasks first; deleting an agent must not silently discard its task work.

Restoring an archived managed task board requeues its planned human reminders, including reminders whose time passed while the board was archived. Delivery still rechecks the original creator and recipient’s current access; restoring a board does not authorize new agent work. An archived board takes no writes from its tasks either: a case settled in the Inbox meanwhile leaves its task as it was, and restoring the board moves the task to done or cancelled then. Reopening a case whose task's board is archived is refused with `TABLE_ARCHIVED`.


A member with table-creation permission gets their missing private task table on the first visit to **Tables**. Existing tables are reused; opening the page does not create an organization or agent backlog. Projects offer **Task table** to create or open theirs. Without creation permission, existing accessible tables remain available and the application does not attempt a refused creation.

Inbox surfaces a task when a person needs to act or review its result; it is not a second task store. Watches, mail triggers and routines may produce Inbox cases without creating task records. Create a task for a concrete commitment that needs follow-through, not for every incoming event. An agreed table convention can be remembered with its verified table id; live task state remains in the table.
