# Building a page to publish

A published page is read by somebody who was not in the conversation, often
weeks later, sometimes on a phone. Build for that reader: the answer first, the
detail under it, nothing they have to scroll past to learn whether it matters.
Choose the visual direction for that reader and purpose. A product-style report
can use the kit's neutral defaults; an editorial story, school activity or playful
App can use its own palette, typography and composition. Read
`references/styles-and-deliverables.md` for directions and `references/ui-components.md`
for reusable controls. Keep runtime and accessibility requirements in every style.

**Start from a template** (below) rather than an empty file. Every page,
template or not, follows the skeleton and the structural rules - the publish
result warns about a page that does not.

## The skeleton - every page, in this order

```html
<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Weekly sales - 22 Sep 2026</title>
  <link rel="stylesheet" href="lib/agenticos-3.css">
  <script src="lib/chart-4.5.1.umd.min.js"></script>
  <script src="lib/lucide-1.46.0.min.js"></script>
  <script src="lib/agenticos-3.js"></script>
</head>
<body>
  <main class="ao-page">
    <header class="ao-header">
      <div>
        <div class="ao-eyebrow"><i data-lucide="chart-no-axes-column"></i>Sales</div>
        <h1>Weekly sales - 22 Sep 2026</h1>
        <p class="ao-subtitle">Revenue is up for the third week running.</p>
        <div class="ao-meta">
          <span><i data-lucide="calendar"></i>15-21 Sep 2026</span>
          <span><i data-lucide="database"></i>CRM export</span>
        </div>
      </div>
    </header>

    <section class="ao-section">...</section>

    <footer class="ao-footer">...</footer>
  </main>
  <script>/* your own script, last */</script>
</body>
</html>
```

- **`<!doctype html>` is the first line.** Without it the browser draws the page
  in quirks mode and tables come out in a different text size.
- **The viewport meta**, or a phone shows the page zoomed out.
- **`lang`** is the reader's language; numbers and dates follow it.
- **Load order:** the stylesheet, then the libraries the page uses (Chart.js
  only with a chart), then `lib/agenticos-3.js`, then your own script.
- **`main.ao-page`** holds everything (`ao-page ao-page-narrow` for something to
  read rather than scan).
- **The header is one block.** `header.ao-header` holds one `div` with, in order,
  the eyebrow, the `h1`, the subtitle and the meta line. Buttons or tabs for the
  whole page go in a second child, `div.ao-header-actions`. For an icon beside the
  title, wrap them:
  `<div class="ao-header-title"><span class="ao-header-icon"><i data-lucide="ticket"></i></span><h1>...</h1></div>`.
- **The subtitle is the answer** in one sentence. The meta line is short facts -
  period, source, "Live" - never a sentence.

## What the page can load

The page runs in an isolated frame with **no network**. It cannot fetch data,
call an API or load anything from a CDN. Data you only need once goes in the
page; records that should stay current arrive through `agenticos.onData` (see
"Live data" below).

The deployment serves a small set of files beside the page, by these relative
addresses:

| File | What it gives you |
|---|---|
| `lib/agenticos-3.css` | The product's look, light and dark, and every class below |
| `lib/agenticos-3.js` | `window.AO`: chart defaults, number formatting, icons, tabs, `AO.onData`, `AO.records` |
| `lib/lucide-1.46.0.min.js` | Lucide icons, as `window.lucide` |
| `lib/chart-4.5.1.umd.min.js` | Chart.js 4, as `window.Chart` |
| `lib/d3-7.9.0.min.js` | d3 7, as `window.d3`, for anything Chart.js cannot draw |
| `lib/leaflet-1.9.4/leaflet.js`, `leaflet.css` | Leaflet 1.9, as `window.L`, on the deployment's map tiles when it has any |
| `lib/topojson-client-3.1.0.min.js`, `lib/world-atlas-2.0.2-110m.js`, `lib/agenticos-worldmap-1.js` | `window.AOWorldMap.draw`: a world map in SVG - countries shaded by a value, pins, routes - with no tile server; load them after d3, in this order |
| `lib/agenticos-map-2.js` | `window.AOMap.itinerary`: numbered pins in order, pause and replay, stop cards - on map tiles, or as an outline without them |

Anything else you need, inline it: your own script, your own styles, images as
`data:` URIs. Never paste a whole library in when the set has it.
`lib/agenticos-2.css`, `lib/agenticos-2.js` and `lib/agenticos-1.css` are still
served for pages published against them; build new pages on version 3, and load
the CSS and the JS of the same version.

## Structural rules

- **Only the kit's classes.** Use the classes in the table below, or inline
  styles and a `<style>` of your own for anything else. A class that is not in
  the table does nothing, however likely its name sounds.
- **A table** is `table.ao-table` inside `div.ao-table-wrap`, with the header row
  in `<thead>` and the rows in `<tbody>` - from script, `table.createTHead()` and
  `table.createTBody()`, never rows appended straight to the table. Inside a card,
  use `ao-card ao-card-flush` and put the wrap straight in it.
- **`ao-num` is for numbers and dates**: on the `th` and every `td` of that
  column, and nowhere else. A status column is text.
- **A state is a message, not a gap.** Before data, `div.ao-loading`; for no
  data or nothing found, `div.ao-empty`. Inside a table wrap they are padded.
- **Icons are `<i data-lucide="name"></i>`**, never emoji unless the person asked
  for emoji. An icon added by script later is drawn too; `AO.icons(element)`
  draws one at once.
- **Badges for a status word**: `span.ao-badge`, with a tone class only where the
  tone means something.
- **Charts** go in `div.ao-chart` (or `ao-chart-sm`, `ao-chart-lg`) around a
  `canvas`, created with `AO.chart("#id", () => config)`.

## The kit's default style

The kit provides neutral, flat product components. They are a starting point,
not a restriction on generated Apps. Preserve a supplied brand; otherwise choose
a deliberate, consistent direction using semantic color tokens and a readable
type hierarchy. Custom classes and a scoped `<style>` block are supported.

- Keep feedback colors meaningful and distinct from decorative accents. A
  selected option, keyboard focus, error and disabled control must remain legible.
- Use borders, depth, illustration or colored surfaces when they clarify structure.
  Avoid effects on every element and unrelated decorative dashboards.
- Use readable sentence-case labels. A short editorial kicker can be uppercase;
  do not make body copy or controls difficult to scan.
- Use icons where they help a label be found. Choose illustration or emoji when
  it fits the audience; do not replace essential text labels with unexplained symbols.
- Format numbers with the page's locale. `AO.format.number`, `compact`, `percent`,
  `currency`, `date` and `delta` are available when the AO script is loaded.
- `AO.chart` supplies responsive defaults and a neutral palette. A deliberate
  chart palette may override it; maintain distinguishable series, labels and
  contrast in every supported theme. `AO.color` reads a token after styling loads.

An organization may have edited this skill to describe its own brand. Follow
that explicit direction and preserve its meaning in phone and PDF layouts.

## Every class

This is every class `lib/agenticos-3.css` defines.

| Class | For |
|---|---|
| `ao-page`, `ao-page-narrow` | The width: a dashboard, or something to read |
| `ao-header`, `ao-eyebrow`, `ao-subtitle`, `ao-meta` | The header: one block of small label, title, one-sentence answer, then facts with icons |
| `ao-header-title`, `ao-header-icon` | An icon in a box beside the title |
| `ao-header-actions` | Buttons or tabs for the whole page, to the right of the title block |
| `ao-section`, `ao-section-header`, `ao-section-title`, `ao-section-desc` | A titled part of the page |
| `ao-grid-2`, `ao-grid-3`, `ao-grid-4`, `ao-grid` | Rows of cards that stack on a phone |
| `ao-stack`, `ao-row`, `ao-spacer` | A column with gaps; a wrapping row; the gap that pushes the rest of a row right |
| `ao-card`, `ao-card-header`, `ao-card-title`, `ao-card-desc`, `ao-card-flush` | A surface; flush for a table or list that runs to its edges |
| `ao-stat`, `ao-stat-label`, `ao-stat-value`, `ao-stat-foot`, `ao-delta` | A number with its label, its change and what the change is against |
| `ao-up`, `ao-down` | Better and worse, on a delta or a word |
| `ao-kpi-label`, `ao-kpi-value` | Older names for `ao-stat-label` and `ao-stat-value` |
| `ao-table-wrap`, `ao-table`, `ao-num`, `ao-strong` | A table that scrolls sideways on a phone; a number column; the row's name |
| `ao-tabular` | Digits of equal width outside a table |
| `ao-caption` | A line above a list: how many there are, what it is filtered by |
| `ao-note` | A line under a list: that it is cut, or that a filter no longer applies |
| `ao-list`, `ao-list-item` | Records as rows of a list instead of a table |
| `ao-loading`, `ao-skeleton` | Before the data: a line with a spinner; a grey bar standing in for text |
| `ao-empty` | No data, or nothing found |
| `ao-live` | "Live": a dot saying the records are read when the page is opened |
| `ao-badge`, `ao-badge-success`, `ao-badge-warning`, `ao-badge-danger`, `ao-badge-info`, `ao-badge-outline` | A status word; `ao-badge-info` is neutral but stands out |
| `ao-callout`, `ao-callout-warning`, `ao-callout-danger`, `ao-callout-success` | The one thing to know, with an icon first |
| `ao-kv` | A `dl` of labels and values |
| `ao-progress` | A bar: `<div class="ao-progress"><span style="width: 62%"></span></div>` |
| `ao-icon`, `ao-icon-box` | An element sized like an icon; an icon in a small square |
| `ao-tabs`, `ao-tab` | A segmented control; `data-ao-tabs` wires it (below) |
| `ao-toolbar`, `ao-input`, `ao-select`, `ao-button`, `ao-button-primary` | Filters and controls above what they act on |
| `ao-chart`, `ao-chart-sm`, `ao-chart-lg` | A chart's box: 18rem, 12rem, 24rem high |
| `ao-legend`, `ao-swatch` | A legend of your own, when the chart's is not enough |
| `ao-footer` | Sources, method and when it was made, at the bottom |
| `ao-muted`, `ao-small`, `ao-mono`, `ao-truncate`, `ao-link` | Text helpers |

Tabs switch panels without script of your own:

```html
<div data-ao-tabs-scope>
  <div class="ao-tabs" data-ao-tabs>
    <button class="ao-tab" data-ao-tab="30d" aria-selected="true">30 days</button>
    <button class="ao-tab" data-ao-tab="90d">90 days</button>
  </div>
  <div data-ao-panel="30d">...</div>
  <div data-ao-panel="90d" hidden>...</div>
</div>
```

## Start from a template

Three templates are files of this skill. Read the one that fits and replace its
data rather than starting from an empty page:

- `templates/dashboard.html` - numbers at a glance: a header, four stats with
  their change, a tabbed chart, a table, a footer.
- `templates/report.html` - something to read: the answer in a callout, key
  facts, sections, a table, next steps.
- `templates/live-table.html` - records from a table that stay current: a
  binding drawn with `AO.records`, with its loading, empty and unavailable states.

Keep static data in one `const data = {...}` at the top of the script, as numbers
rather than formatted strings, so the next refresh changes one place. Data you
bound to a table does not live there: it comes from `onData`.

## Rules for the content

**The title says what and when.** `Weekly sales - 22 Sep 2026`, not `Report`.
Under it, one sentence that answers the question - the thing a reader who stops
there should take away. Say where the numbers came from and when, in the meta
line.

**One page, one question.** A page that answers three questions is three pages.
Do not show the same number twice: a stat card and a table row with the same
figure is one of them too many.

**Say what a change is against.** `+37` means nothing; `+37 vs the day before`
does. A change that is bad when it rises (refunds, errors, cost) is red when it
rises. With no previous value, show no delta - not "no previous day".

**Write in the reader's language**, and set `lang` on `<html>` to it.

**Links to other sites work**, but the reader is asked before one opens. Link
your sources; do not rely on a link for the page to make sense.

**Reuse the name** every time you refresh the same page, so the link people
bookmarked shows the new version. `list_artifacts` shows the pages you have.

**Check it on a phone in your head**: the grids stack, tables scroll, nothing is
wider than the screen.

## Live data

When the page shows records from a Virtual Table, bind it to a query instead of
copying the records in: pass `bindings` to `publish_artifact` - a table, or a
saved view whose filters and sort are copied, plus the fields, filters, sort and
limit you need - then read them in the page. Everyone who opens the page reads
the same records, with its owner's access.
For a table of records, let the kit draw it:

```js
AO.records("#tickets", null, { text });          // a loading line until the data comes
agenticos.onData(function (data) {
  AO.records("#tickets", data.tickets, {
    columns: ["title", "status", "opened"],        // optional: field names, in order
    badges: { status: { Open: "warning", Closed: "success" } },
    text,                                          // the states' words, in the page's language
  });
});
```

`AO.records(target, binding, options)` empties `target` and draws the binding
there: a `thead` from the fields' labels and a `tbody` of the records, numbers
and dates formatted and right-aligned, a single or multiple choice as badges,
every value written as text. With no binding it draws `ao-loading`; an
`unavailable` binding and an empty one draw `ao-empty`; a cut list adds an
`ao-note`. `options.text` takes `loading`, `unavailable`, `empty`, `truncated`
(`{count}` is the number shown), `yes` and `no`;
`options.labels` renames a heading and `options.format` (`{field: (value,
record) => text}`) writes a column your way. `AO.onData` is the same call as
`agenticos.onData`.

Drawing something else - stats, a chart, cards - from the records:

- **`onData(render)` is the default.** It runs with the first data and again on
  every refresh, so draw from scratch each time. `agenticos.data` is a Promise
  of the first data only.
- **Draw a loading state first** (`ao-loading` or `ao-skeleton`), then the data.
- **Draw `unavailable`.** A binding whose `status` is `unavailable` serves this
  viewer nothing. Show `ao-empty` "No data", not an empty chart.
- **Show a cut list.** When `truncated` is true, say the list is cut and why:
  `limit` is `records` or `bytes`. `count` is how many records you got.
- **Never `innerHTML` with record text.** Use `textContent`; a record is
  whatever somebody typed.
- Each record is `{id, <field>: value}`. Each field in `fields` has its `label`,
  `type`, `options` and `state`.
- Binding names: lower-case letters, digits and `_`. Field names: words of
  letters, digits and `_` with single spaces, any case - `Status` and `Created At`
  work, read as `record["Created At"]`. Both at most 64 characters; at most 5
  bindings and 50 fields per binding.

A workflow's log is the second thing a page can read live: a binding with
`"kind": "workflow_log"`, the `workflow` (id or exact name, one bound to this agent), and either `lines`
(the newest N, at most 500) or `per_day` with `days` (7, 30 or 90) and `tz`;
optionally `step`, `outcomes`, `run` and `include_test`. Lines arrive as
`records` (`{id, created_at, step, outcome, status, message, run_id}`), per-day
counts as `days` (`[{day, counts: {outcome: n}}]`) with `total`, `window_days`
and `tz`; draw a count per day with `AO.chart`. A page that reads a log cannot
have a public link.

Data you need once still goes inline.

**Binding data is a decision for the page's owner.** Everyone who can open the page
reads the records, whatever their own access to the table, so bind only what all of
them may see - and the check you cannot make is the owner's. The publish result lists
each query in words; read it, because it is what the owner agrees to. When its
`consent` is `pending`, tell the person the owner still has to confirm the data in the
console, and that everyone else sees `audience` until then. A binding whose reason is
`awaiting_consent` is not a bug in the page. To share the page, call `share_artifact`:
it only asks, and the owner answers in the console.

## Actions: a button that starts a workflow

A page can start a workflow, never do the work itself. Declare it when you publish: pass
`actions` to `publish_artifact` - `[{"workflow": <id or exact name>, "label": "Approve"}]`,
at most 5. Only a workflow from `list_workflows` (bound to you) that starts from a Manual
or API trigger, and that the person you act for may run, can be one; the result's
`actions` lists what was declared. A run with no person behind it cannot declare any.
Omit `actions` to keep the current ones, `[]` to remove them. A Markdown page has none.

In the page, call `AO.run(action, input)` (the same as `agenticos.run`, without the kit). `action` is the
workflow's id or your label, and `input` is an object of exactly the values its trigger
declares: `list_workflows` shows the fields, and a missing, extra or wrongly typed value
is refused. It returns a Promise of the finished run - `{status, output_text,
output_structured, error_message, paused, run_path}` - and `AO.onRun(fn)` hears each
change on the way (`fn` also gets `id`, `action` and `finished`).

```js
var note = document.getElementById("note");
function words(error) {
  return error.message === "cancelled" ? "" : "Could not run it: " + error.message;
}
button.addEventListener("click", function () {
  button.disabled = true;
  note.textContent = "Waiting for you to confirm...";
  AO.run("Approve", { ticket: input.value }).then(
    function (run) {
      if (run.paused) note.textContent = "Waiting on someone; open it from the list above.";
      else note.textContent = run.status === "succeeded" ? run.output_text : run.error_message || run.status;
    },
    function (error) { note.textContent = words(error); }
  ).finally(function () { button.disabled = false; });
});
```

- **Run only from a click or a submit.** Never on load, on a timer or in a loop: the
  viewer is asked to confirm every run, and a page that asks unprompted is declined,
  then, after three declines, ignored until it is opened again.
- **The viewer decides.** A dialog shows the workflow's own name, your label in quotes and
  every value. The run is theirs - their access, their budget - so say what will happen
  in plain words next to the button, and do not promise a result.
- **Show the wait.** The Promise settles when the run finishes, which can take a minute. Disable
  the button and say so; a run waiting for an approval reports `paused` with a `run_path`
  and may not finish for hours, so do not block on it. When the console stops following
  a paused run, the Promise settles with `paused: true` (and `AO.onRun` gets that last
  state), so re-enable the button in `finally` as above.
- **Handle every rejection.** The error's `message` is a short code, and `problems`
  (`[{field, kind}]`) comes with `invalid_input`. `cancelled`: the viewer said no; say
  nothing alarming, leave the button. `busy`: another question is open; try again once it
  is closed. `too_many_cancels`: stop offering it. `not_ready`: the page has not finished
  loading. `unknown_action`, `not_found`, `unavailable`: this viewer cannot run it here;
  say so. `invalid_input`: fix the field named. `rate_limited`: wait a minute. `failed`:
  the console lost track of the run. `page_changed`: the page was replaced. A page that
  cannot ask at all (a public link, an embed, a preview) rejects with `unavailable`.
- **Outputs are text.** Write `output_text` and `output_structured` with `textContent`,
  never `innerHTML`. A run's files reach the page only as names and ids, in a task
  (below); never their bytes.
- **Say it is a workflow.** A page showing a button should still read sensibly where it
  cannot run (no actions for this viewer, or a shared link): hide or disable the
  button, and keep the numbers.

## A form on the public link

On a public link or an embed there are no actions: nobody there can confirm a run. To let
a visitor send something - a contact request, an order - declare a form when you publish:
pass `form` to `publish_artifact`, the id or exact name of a workflow from
`list_workflows` that starts from one published Form trigger. The result's `form` names
it, or says `kept`. Omit `form` to keep it, `""` to remove it. A run with no person behind
it cannot declare one.

In the page, `AO.submit(values)` (the same as `agenticos.submit`) sends exactly the
form's fields and resolves with `{status: "sent"}`. Nobody is asked first; the visitor
sees what was sent under the page. It works only on the public link and in embeds -
in the console it rejects with `unavailable`, so a page shown to members as well uses
an action there.

```js
form.addEventListener("submit", function (event) {
  event.preventDefault();
  button.disabled = true;
  AO.submit({ name: nameInput.value, email: emailInput.value }).then(
    function () { note.textContent = "Thank you - we will be in touch."; },
    function (error) {
      note.textContent = error.message === "invalid_input"
        ? "Please check: " + (error.problems || []).map(function (p) { return p.field; }).join(", ")
        : error.message === "rate_limited" ? "Too many requests - try again in a minute."
        : "This form is not available right now.";
    }
  ).finally(function () { button.disabled = false; });
});
```

Send only from a submit or a click, once per click, and only what the visitor entered.

## Tasks: files, answers and results that last

A person works through an App in a **task**: they start one in the bar above the page
and say where its files are kept - a Project folder its members see, or a personal task
only they see. The task keeps the page's answers, the files the person gives it and what
each run delivers, so they can close the page and come back. Use one whenever the work
takes files or more than one sitting.

- `AO.onTask(fn)` calls `fn` with the open task, or `null` with none (a public link, an
  embed, no task chosen yet), and again on every change: `{id, title, status,
  destination, state, state_version, can_continue, inputs, results}`. `inputs` are
  `[{id, field, name, content_type, size, available}]`; `results` are the same with
  `run_id`. Draw from it every time it is called. With `can_continue` false the person
  may only read: disable what changes the task.
- `AO.saveTask(state, {confirmed})` keeps the page's answers (an object, at most 64 KB)
  with the task. Save on a change the person made, not on a timer. `conflict` means
  someone saved a newer version: draw the task `onTask` gives you and let them redo it.
- `AO.chooseFiles(field, {multiple})` asks the person for files for one of your actions'
  `file` or `files` fields - from their computer or the task's Project - and resolves
  with the files added. `AO.removeFile(id)` takes one out; `AO.openFile(id, {download})`
  opens or downloads an input or a result in the console. The page never sees a path or
  a byte.
- A workflow's `file` field takes one input id (`files`: an array of 1-20) as its value
  in `AO.run`: `AO.run("Review", {contract: task.inputs[0].id})`. The run gets the file
  itself; the files it delivers are saved to the task (and its Project folder), and the
  run's result carries them in `files` once `delivering` is false.
- Each rejects with a code: `no_task` (no task open: ask the person to start one in the
  bar above), `read_only`, `cancelled`, `busy`, `unknown_file`, `conflict`, `too_large`,
  `invalid`, `failed`, and `unavailable` where the page cannot ask at all.

```js
var task = null;
AO.onTask(function (open) {
  task = open;
  start.disabled = !task || !task.can_continue;
  list.replaceChildren.apply(list, (task ? task.results : []).map(function (file) {
    var item = document.createElement("button");
    item.textContent = file.name;
    item.addEventListener("click", function () { AO.openFile(file.id); });
    return item;
  }));
});
pick.addEventListener("click", function () {
  AO.chooseFiles("contract").catch(function (error) {
    if (error.message === "no_task") note.textContent = "Start a task above first.";
  });
});
start.addEventListener("click", function () {
  var given = task.inputs.filter(function (file) { return file.field === "contract"; });
  AO.run("Review", { contract: given[0].id }).catch(function (error) {
    note.textContent = error.message === "cancelled" ? "" : "Could not run it: " + error.message;
  });
});
```

## Changing a page you published

A published app's source is stored independently of the conversation's sandbox.
If the original file is absent in this conversation, call `read_artifact` with
its existing name. Recover it from the earlier publication result in this
thread; do not invent a handle or infer that the app is gone from an empty
workspace. You can use the returned source directly or write it into the current
workspace for a larger redesign. Republish under the same name to keep one app
and its link, with earlier versions retained. Respect an edit refusal: access to
view an app alone is not permission to change it.

Do not rebuild a page to change a word. Call `read_artifact` with its name,
then `publish_artifact` with the same name and `edits`: each edit replaces text
that appears exactly once, copied from what `read_artifact` returned. If the
page changed since you read it, you are told to read it again.

Rebuild from the data when the numbers change; edit when the page does.
