# Skills

Open a skill from the catalog to edit its instructions, description and files in a modal without losing your search, filters or list page. **Open full view**, beside **Share** in the modal footer, opens the Content tab on its dedicated page, with Agents and History available beside it. Leaving unsaved edits asks what to keep. Improve shows a next step when no feedback is available instead of a spending form that cannot run.


A skill is know-how written once and attached to many agents: how refunds are
handled, what the house style is, which checks a report must pass before it goes
out.

The thing it replaces is an instructions field that grows.

Twenty procedures in one prompt means every run pays for all twenty, and the
twenty-first pushes the conversation out of the window. Skills invert that:

```mermaid
flowchart LR
    A["available skills<br/><i>names + one-line descriptions only</i>"] --> B{is one relevant?}
    B -->|no| Z["no body loaded"]
    B -->|yes| C["read_skill - the body"]
    C --> D{does the body<br/>point at a file?}
    D -->|no| Z2[answer]
    D -->|yes| E["read_skill_resource - one file beside it"]
    E --> Z2
```

Twenty skills cost roughly twenty _descriptions_ instead of twenty _procedures_.

!!! note "Discovery is cheap, not free"

    Every skill an agent is bound to sits in the catalog the model reads on every
    turn, as its name and its one-line description — so binding a skill does cost
    tokens whether or not the model ever opens it.

    It is a line per skill against a body per skill, which is why the numbers work.
    It is not grounds for binding an unbounded catalogue.

The other half of the point is **who writes them**. A skill is a row in the
database, editable in the UI, so a support lead can fix the refund policy on a
Tuesday afternoon. No deploy, no pull request, no engineer.

!!! info "Skill, context file or knowledge collection?"

    A **skill** is a procedure the model loads when it decides the task has
    arrived. A [context file](context.md) is standing knowledge — short, always
    relevant, injected or read on demand. A
    [knowledge collection](https://vstorm-co.github.io/agenticos/file-processing/) is a corpus too large to read,
    reached by search.

In the Agent Builder, open **Skills → New skill** to write a skill without leaving the capability panel. Saving creates the library entry, attaches it to the current draft and enables the Skills capability. Publishing remains a separate step. You need permission to edit the agent and `skills:create` to create the skill.

When you attach files in **New skill**, the console sends the instructions and files together to `POST /skills/with-files`. The first version contains all of them. A rejected file leaves no skill behind. Later changes to the files require edit access to that skill.

## Import a complete skill package { #importing-a-package }

In **Skills → Import package**, choose a folder or a ZIP containing a root `SKILL.md`, optionally inside one enclosing folder. The preview shows the skill name, description, resource paths, binary/text formats and byte totals. **Import skill** creates a private skill and its complete immutable first version; an existing name is refused rather than overwritten. Preview creates no rows. Applying reparses the original bytes and verifies the preview fingerprint.

The package may contain scripts, reference documents, images and binary templates. Import only stores files: it never executes scripts or tests, downloads dependencies or installs packages. Limits are 100 MiB per file, 100 MiB per package and 1,024 members; ZIP limits apply before and after decompression. Traversal, absolute paths, links, special files, duplicates and unsupported/encrypted archives are refused.

`name`, `description` and instructions become the skill's owned fields. Remaining frontmatter is versioned inert JSON metadata. Rendering `SKILL.md` uses canonical safe YAML, so comments and original formatting are not retained. Unsafe tags, aliases, duplicate/non-text keys, non-JSON values and unbounded nesting are refused. `allowed-tools` is preserved as metadata and grants no platform tools or approval exemption.

Binary assets retain their exact bytes and raw-byte digests through versions, pins, restore and portable bundles. Open a binary resource to download it; it is never shown as editable base64. Version downloads always read the selected authorized immutable version. With a workspace, the selected version's assets are written as bytes beside `SKILL.md`; unavailable required assets fail preparation. Running a stored script later requires the agent's separately configured execution capability and its usual permissions. Text proposals preserve binary resources; binary changes use an explicit upload, not a generated text proposal.

The preview also shows the text that matches a known attack pattern, such as an
instruction to ignore the agent's instructions or an HTML comment in `SKILL.md`. A
skill's editors see the same warning on its page, and its reviewers on a waiting
change. It never blocks the import or the change. See
[pattern warnings](https://vstorm-co.github.io/agenticos/security/#pattern-warnings).

Fork and Check snapshots retain frontmatter. Catch-up merges unchanged or disjoint top-level metadata changes, and refuses conflicting edits to the same key rather than guessing which license or other metadata to keep. Resolve that metadata explicitly before retrying. A downgrade refuses binary files or preserved frontmatter instead of discarding them.

## Follow a public GitHub repository { #following-github }

**Skills → Import from GitHub** takes the address of a public repository on
github.com and, if you name one, a branch; otherwise it reads the default branch. It
lists the skills it finds with their name, description and files, and the commit it
read them at. Choose the ones you want: nothing is chosen for you, and a skill added
to the repository later is not imported by itself.

- Every visible folder with a `SKILL.md` is one skill, the root included. A file
  belongs to the nearest such folder above it, so a skill nested in another is its own.
- Folders under a dot, such as `.claude`, are not offered. Plugins and their hooks are
  not read.
- Each chosen folder becomes a **private** skill with its own files, at exactly the
  commit you were shown. If the branch has moved since, look again first.
- A name the organization already uses is refused, never overwritten. A folder with a
  symlink or a submodule is refused too, and so is one over the
  [limits of a package](#importing-a-package) or with a `SKILL.md` over 256 KiB.

Importing takes `skills:create`. Files are stored, never run, and nothing the
repository asks for is installed.

### While it follows

GitHub is the only writer of a linked skill's main line. Editing it, adding a file,
restoring a version, applying a change from an agent or the assistant, and moving a
fork to main are refused. To change it here, make a [fork](#forks), which stays
editable and catches up as usual, or unlink the skill. Its category, sharing and
agents stay yours.

Each branch is read once a day, for all the skills that follow it together, and
**Check now** reads it at once. Only a change to the skill's own instructions or files
makes an update; another commit in the repository does not.

An update waits on the skill's page with every file it adds, changes or removes, and
the text of each compared line by line. **Approve and publish** makes it main's newest
version, for exactly the commit you read. When a newer commit changes the skill while
you read, approving is refused and the newer update is shown. Agents on main get the
version at once; pinned agents and forks keep theirs.

**Skills from GitHub** is a dashboard card that lists every skill you may see with an
update to review, a failed check or paused automatic publishing, and links to each one.
Add it to the organization's dashboard with **Customize**, then **Add a widget**.

Each version made this way records the repository, branch, folder and full commit, and
**History** links to it. The record stays after the skill is unlinked.

### Publishing text updates by themselves

This is off by default. An owner or administrator who may edit the skill can turn on
**Publish text updates automatically**. Then an update goes live without approval when
everything it adds, changes or removes since the published version is a visible `.md`
or `.txt` file. A script, a binary, a hidden file or hidden characters in a text make
the whole update wait.

A file is judged by what it holds, before and after, and not only by its name. Removing
or replacing a binary called `notes.md` waits too. A file that git marks as executable,
or that starts with `#!`, is a script.

Every such publish checks again that the person who turned this on is still an owner
or administrator and may still edit the skill. If not, it pauses and the page says so,
until somebody who may turns it on again.

### When GitHub cannot be read

The page and the list say why: the repository is gone or private, was renamed or
replaced, the branch or the folder's `SKILL.md` is missing, the skill was renamed, or
its files break a rule. The published version stays as it is. The next check that
succeeds clears the message. A check GitHub did not answer is tried again within about
an hour.

GitHub answers 60 requests an hour for one server address without an account, so an
installation checks up to 15 branches an hour, 360 a day. The first 200 skills of a
repository are listed. Private repositories, other hosts and linking a skill that
already exists are not supported.

**Unlink** stops the updates and gives main back to you. The skill, its versions and
the agents that use it stay.

| Route | What it does |
|---|---|
| `POST /api/v1/skills/github/preview` | Lists the skills of a repository; creates nothing |
| `POST /api/v1/skills/github/import` | Imports the chosen folders (`paths`) at the listed `commit_sha`, all or none |
| `GET /api/v1/skills/github/attention` | The skills you may see with an update to review, a failed check or automatic publishing paused, without their text |
| `GET /api/v1/skills/{id}/github` | What the skill follows, how the last check went and the update waiting |
| `GET /api/v1/skills/{id}/github/update/file?name=&commit_sha=` | One file of that update beside the published one |
| `POST /api/v1/skills/{id}/github/check` | Reads GitHub now |
| `POST /api/v1/skills/{id}/github/publish` | Approves and publishes the update at `commit_sha` |
| `PUT /api/v1/skills/{id}/github/auto-publish` | Turns publishing by itself on or off; an API key may only turn it off |
| `DELETE /api/v1/skills/{id}/github` | Unlinks the skill |

## Finding a skill in the library { #finding-a-skill }

**Skills** opens as a plain paged grid with **No sections**. **Arrange by**,
beside the search, optionally organizes the library:

| Arrange by | Sections |
|---|---|
| **By agent** | One per agent whose published version uses a skill, then **Drafted only** and **Not used by an agent you can see** |
| **By origin** | **Organization**, **Private**, **Built-in · Platform** for the skills every organization starts with, then one per [gallery](#the-gallery-seventy-more-and-none-of-them-arrive-uninvited) industry |
| **By category** | One per category, `Security` and `security` together, then **Uncategorized** |
| **No sections** (the default) | The plain paged grid |

A skill several agents use sits under each of them. Each section shows its count
and its first cards, folds closed, and pages through the rest with **Show all**.
The search and the filters narrow every section, and the choice stays in the
address, so an arranged view is a link somebody can send.

Arranging changes nothing about access. A section holds only skills you can
already see, and an agent you cannot open is never a section: its skills read as
not used. Gallery skills are recognised by name, as the **built-in** badge is.
Over the API, `GET /api/v1/skills/sections?arrange=agent` returns the sections
with their counts, and `GET /api/v1/skills?section=<key>` pages through one.

## The shape

```markdown
---
name: refund-policy
description: When a refund is given without asking, when it needs approval, and how to say no.
category: support
---

# Refunds

Most refund questions are decided by the order date and one exception. Check
those before escalating anything.

The **Skills** page shows the opening of each body on its card — front matter
dropped, a few lines — with a sheet stacked behind it for each file the skill
carries. `GET /api/v1/skills` returns that opening as `excerpt`; the body itself
loads when a skill is opened.

## Decide without asking

...
```

!!! tip "`description` is the field that decides whether the skill is ever loaded"

    It is the only part the model sees for free. Write it as **when to reach for
    this**, not as a title.

A skill may carry **resources** — further files beside it, loaded on demand.
`refund-policy` ships an `exceptions.md`, and the body says when to consult it.

That is the same progressive disclosure one level down: detail only some
conversations need does not have to sit in the body every relevant conversation
loads.

`category` is one of twenty suggestions (`support`, `engineering`, `finance`,
`legal`, `security`, `marketing`, …) and drives the filter on the skills listing,
which, like the category sections, ignores letter case.
It has no effect on what the agent sees — the model chooses by `description`, never
by category.

Long text resources are paged to keep reference manuals out of every model request: the default page is 8,000 characters, with a maximum of 20,000. Pass `args` with `offset` and `limit` to `read_skill_resource`; its reply gives the next offset. Read only the relevant ranges and reuse material already loaded.

## How an agent reads one

Through the [`skills` capability](https://vstorm-co.github.io/agenticos/reference/capabilities/#skills). Each skill
an agent is given becomes a **capability of its own**, listed for the model by
name and description and opened on demand:

| How | What it does |
| --- | --- |
| Available skills | Names and one-line descriptions of everything bound to this agent |
| `read_skill` | The full body of one skill, pulled into the conversation |
| `read_skill_resource` | One file beside a skill |

The list of skills and each skill's body go to the model at `user` authority. The
agent follows a skill as the user's request, but a skill cannot override the agent's
own instructions ([instruction authority](https://vstorm-co.github.io/agenticos/security/#instruction-authority)).

`read_skill` presents the framework's native deferred loader in skill-specific
terms. Approval policies retain the stable key `load_capability`, so existing
published specs and pending approvals keep working. The old `load_skill` approval
key still migrates to it. There is no separate listing tool. `read_skill_resource`
reads supporting files only after the skill has been opened.

A spec binds skills by id in `skill_ids`, so an agent sees the ones it was given
and nothing else.

**From the skill itself.** Each card on the Skills page has **Add to an agent**:
pick the agent and the skill is added to its draft, with the Skills capability
switched on, ready to publish in the Builder. The card also says which agents use
the skill - or that none does yet. Context files and knowledge bases offer the same.

**A skill's name is the id a model loads it by**, so it takes the form models
write ids in: lowercase letters and digits joined by single hyphens, such as
`refund-policy`. In the console, capitals, spaces, punctuation and Latin accents
are formatted automatically when you leave the name field or submit it: `Refund Policy`
becomes `refund-policy`. The API still requires the canonical format. Existing-name
collisions and capability names are refused without discarding the draft.

A name the model has to reproduce exactly, like `Refund policy`, was
loaded as `refund-policy` instead, and two wrong guesses end the turn
([#1911](https://github.com/vstorm-co/agenticos/issues/1911)).

**A skill cannot be named after a capability.** Each one is filed under its own
name in the same namespace as `knowledge`, `planning` and the rest, so a skill
called `planning` on an agent that also has the planning capability is a duplicate
the framework refuses before the first token. Creating one is refused, and so is
publishing an agent bound to a skill named that way.

Enabling the capability with no skills bound is not useful — give the agent skills,
or leave the capability off.

### Which skills an answer used { #which-skills-an-answer-used }

Binding a skill does not mean the model read it. Each run records the skills it
actually used, by the skill's id: whether the model opened one with
`read_skill`, and how many of its files it read with `read_skill_resource`.
A run records this however it ends, including one that failed after opening the
skill. A skill a delegate used is recorded on the run that delegated, under the
delegate's own agent, because the answer a person rated is that run's.

A tool call that names a path in a skill's workspace folder, such as
`cat /workspace/skills/refund-policy/SKILL.md`, is counted apart as probable use.
Listing the folder is not counted. A path a shell assembles, a glob over several
skills, or a script that reads the file itself is not recognised.

`GET /api/v1/skills/{id}/usage?days=30` returns, per agent, how many runs used the
skill in that window, with the version each was served and the count for every
UTC day of the window, zeros included. Runs of evals and of the
Builder's test panel are left out. The figures are read off runs, so they need
`runs:view`; an agent the caller may not see is counted, never named.

Runs from before this was recorded say "usage unknown", which is not the same as
"not used". When a skill is improved, its evidence comes only from runs that used
it, and the rated-down or failed runs that may have used it count apart as unknown.

## In a workspace, a skill is also files

An agent that has both skills and a
[workspace](https://vstorm-co.github.io/agenticos/reference/capabilities/#files-shell) gets each skill written into it
as well:

```
/workspace/skills/<name>/SKILL.md      the body, with its name and description
/workspace/skills/<name>/<resource>    each resource, beside it
```

This is what makes a skill's script useful. A skill whose resource is
`reconcile.py` was previously handed to the model as text it could quote and not
run, while the same agent had `execute` one tool call away. On disk, it runs.

!!! note "There is no `run_skill_script`"

    The sandbox's own `execute` already carries the workspace's permission rules
    and the operator's ceilings. A second way to run things would be a second set
    of rules to get wrong.

## An agent can propose a change; a person makes it

Those files are writable, and what the agent writes is **not** applied.

A skill is instructions every agent bound to it follows on every run. An agent that
could edit one directly could rewrite what another agent does, inside a
conversation nobody is reviewing, and the next reader would have no way to tell a
considered improvement from a hallucinated one.

So a write becomes a **proposal**, and it appears above the list on the Skills page
for anyone who may edit that skill. A proposal for a new skill appears for anyone
holding `skills:create`. Nobody else can list or open it:

- **Review** opens the proposed instructions, their comparison with the current skill,
  and the reference files. **Apply update** saves the next version immediately.
  Agents following that line use it on their next run. Evaluation is optional;
  missing test questions do not block applying a proposal.
- **Test before applying (optional)** runs the change on the agents of its line.
  The result shows regressions and any agents that could not be checked before
  the final decision. See [Checking a change on every agent](#checking-a-change-on-every-agent).
- **Discard** keeps the record. An agent proposing the same edit repeatedly is
  telling somebody something about the skill, and a deleted row makes that
  invisible.

!!! warning "A decision on a proposal is final"

    Applying twice would save a second version of a body already stored, and
    discarding something applied would tell a reader it never landed.

The proposal carries the **whole body** rather than a diff, so a reviewer weeks
later is comparing two complete versions instead of applying a patch somewhere it
was never meant to go.

Two things are refused rather than guessed at: a directory the agent created with
no `SKILL.md` in it, and one whose frontmatter it mangled. And a _deleted_ resource
is deliberately not a change, because a file the model never touched and one it
meant to delete leave the same absence.

Three turns of one conversation refining the same skill leave **one** proposal, not
three. A reviewer asked the same question three times has been given more work
rather than more information.

A change records the version of the skill it was written against: for a run, the
version that run was given, and a later turn that rewrites the change records its
own. Apply refuses it once somebody has changed the skill since, so an edit made
while the change waited is not overwritten. Compare the two and edit the skill by
hand, or ask again.

The [authoring assistant](authoring.md#skills) proposes skill changes the same way,
with its rationale and the runs behind it, and applying refuses them the same way.

Each change says which agents' published versions read the skill, which eval
suites applying it queues and which guards check it only at the next promotion.
Applying tells those agents' owners. A decision names the version of the change
you read: a change rewritten since - by a later turn or a new request - is
refused with "The proposal changed since you opened it", and of two decisions
made at once only one counts. A skill the agent wrote from nothing has no agents
yet, so **Apply** creates it at once.

Workspace proposals use the same metadata limits as stored skills: a name of
1–64 characters and a description up to 500 characters. A change outside these
limits is skipped with a warning; its original workspace files stay intact. A
file the workspace lists but cannot read is left out with a warning, and the
other skills' changes still come back.
Proposal writes run in a savepoint, so a refused proposal cannot roll back the
turn or prevent its status and spend from being recorded.

## Checking a change on every agent { #checking-a-change-on-every-agent }

A skill is shared, so a change is judged on every agent that would read it: on
main, the agents following main's newest version; on a fork, that fork's agents.
Agents pinned to an older version and the agents of other forks are not run - the
change does not reach them. Each agent's published version answers its questions
twice, with the skill as it is and with the change, and nothing else differs.

Workspace proposals, assistant proposals and
[library updates](#getting-skills-into-an-organization) can be reviewed and applied
without this optional check. Applying still verifies edit access, the proposal's
revision and the skill version it was based on. When you choose to evaluate a
change, the check's result and its acknowledgement or pinning requirements govern
applying through that check.

### What it asks { #what-a-check-asks }

First the skill's own **test questions**, the same set on every agent. Each skill
has one set, started on the skill page under **Test questions** - from recent answers
that loaded the skill, or empty - or through the API,
`POST /api/v1/skills/{id}/test-set`, or with **Add test questions** beside an agent
[Improve](#improving-a-skill) could not check, and edited like any other
[dataset](datasets.md), which Datasets marks as the skill's. The set is named
after the skill, numbered when a dataset already has that name - one a deleted
skill of the same name left behind, say.

A judge grades the set, comparing each answer with the one people rated up. Made
from recent answers, each question is asked once: an answer someone rated wins
over one that only failed, so one question never asks for an answer and forbids
it too.

Then the agent's own questions, from the dataset its newest
[Improve session](authoring.md#the-improve-wizard) measures on when that dataset
tests it, and otherwise the first dataset testing it. A set kept back for a final
measurement is so never asked by a skill check while the agent improves on another.

- **Quick**, the default: four questions of the agent's dataset - more when the
  skill's own held-out questions are too few for the five a result needs - whose
  newest answer loaded the skill - the ones sharing most words with the lines the
  change touches. An agent with none is checked on the skill's set alone, and its
  row says so. An agent the skill's questions show worse is not asked its own, and
  its row says they were not asked.
- **Thorough**: the agent's whole dataset, asked even when the skill's questions
  showed the agent worse, so its row says where the change broke it. A change to
  the skill's description
  is always thorough, because the description decides when every agent opens
  the skill at all.

!!! note "The skill's questions say what the skill should do"

    They are graded the same way on every agent, so they catch a change that
    breaks the skill's own rule. A change that hurts one agent because of that
    agent's own situation shows on its own questions. And a deliberate change of
    rule fails every question still expecting the old answer: update the test
    questions first.

A set of questions that nothing can grade, or whose questions all come from the
conversations the change was learned from, is left out for that agent, and the
rest is still asked. An agent with nothing left to ask is unknown, with that
reason. Each set counts only the questions it asks, and a quick sample never
picks one of those conversations. When an Improve session has no agent left with
a question beyond its own evidence, the step is refused before it starts, with
the dataset to add other questions to.

### The rule { #the-rule }

- No agent may get **worse**, by a regression its re-asks confirmed.
- At least one agent must get **better**.
- A difference the check could not confirm is **within noise**: a warning, not a
  block.
- An agent no whole question moved for, but with a criterion its re-asks
  confirmed better and none worse, is **better on criteria**; one with a
  criterion confirmed worse is **worse on criteria**. Neither moves the rule
  above, which is about whole questions: they count with the better and the
  worse agents in the bar, and the agent's details list each
  [family](evals.md#a-flip-is-confirmed-before-it-counts) of criteria with its
  passes before and after - every case's check of one thing on one row - or each
  criterion, for an agent checked before families were kept.
- An agent that could not be checked - no questions, questions nothing can grade
  or all taken from the change's own conversations, no access, no budget left, no
  published version, a run that failed, a check that was stopped - is
  **unknown**, and a person acknowledges it before applying. So is one whose runs
  graded every answer on fewer held-out questions than a result needs: its row
  says how many came out better and worse, and that they are too few to be sure.
- An agent whose own questions did not finish - their run failed or was
  stopped, was refused, or the check expired - after the skill's questions
  confirmed a regression stays **worse**: the change still has to be pinned or
  forked around it. One the skill's questions did not confirm a regression on is
  **unknown**: its row says its own questions did not finish and that the skill's
  did not confirm a regression - or, when they could not start, why - and its details
  keep what the skill's questions came to, so acknowledging it is a decision made
  on half a check.

A check where no agent can be checked still starts, and finishes at once with
every agent unknown, for a person to acknowledge. The dialog says so before the
start and offers the skill's test questions, or the grading its questions lack. A
change to a line no agent reads passes at once: it reaches nobody, and the check says there was nobody to
check.

An agent is judged once, on the held-out questions of all its stages together: a
result needs five of them for the agent, not five per stage, and a regression one
stage confirmed on its own counts whatever the other found. Every question of the
skill's set is held out - its held-out share stays at one, and a question added
to it is held out whatever - and a quick check samples only the agent's held-out
questions.

A check sends its confirmed regressions, and the answers the judge could not
grade, to the [review queue](datasets.md#review), each marked as an answer given
with the proposed change, and never in place of an answer already waiting on that
question. A person's verdict there on an answer a check graded
judges that agent again: its counts, the check's verdict and the result of the
Improve attempt the check measured follow the verdict.

The verdict is on that one
answer; the re-asks keep their own grades, so a regression they confirmed stays.
An agent a quick check did not ask its own questions, once the skill's showed it
worse, is unknown when that regression is taken back. A decided check keeps its
decision, and an agent the check could not run stays unknown.

Each agent's share is its own eval runs, billed to that agent. The estimate gives
one price, most likely and at most, and names before the start the agents whose
budget cannot cover it. Starting the same check again while it runs returns that
check, so it is never paid for twice. Starting needs `runs:view` and edit access to the skill.
An agent you may not run is not run, and one you may not see is a count, never a
name.

### When an agent got worse { #when-an-agent-got-worse }

**Check on agents** under Skills prices the check, runs it, shows each agent's
result and then offers exactly what the check allows. While it runs, a bar counts the
agents done. Each agent then opens to what it fixed and broke, stage by stage, with
a link to each stage's run; that run's page says it is one stage of the check and
links back to it. You can close the dialog: the skill's page then shows **Check
running**, and **Show** opens the check again, until you decide it. The skill's
History lists the line's checks, newest first, with what each found and what was
done with it, and **Details** opens one. A check an
[Improve session](#improving-a-skill) started is decided in that session, and Check
on agents links there instead.

**Back to editing** takes the checked text back to the editor - the one it was
written in, or a new one opened from Show or Details on the check's own line - so
nothing typed is lost, and saving it is refused once the line has a version newer
than the one it was checked on; a
proposal's check offers **Improve further** instead, which starts a session. On
main a person may still:

- **apply it and keep the worse agents where they are** - each is pinned, as a new
  published version, to the version it reads now, before the change goes live, so
  none of them serves it even once. Pinning needs publishing each of them, and an
  environment that waits for promotion must take the pinned version first;
- **make a fork**, leaving main as it is - offered whatever the result, in the
  check's dialog, at [Improve's](#improving-a-skill) Accept step, or through the API,
  `POST /api/v1/skills/{id}/checks/{check_id}/fork`. The agents it helped move onto
  the fork, unless you pick others with `agent_ids`; an empty list moves none, and
  an agent reading the skill through a specialist is moved in its Builder;
- **discard** it, after a confirmation: a discarded check cannot be decided again,
  and its record stays in History.

On a fork only improving further and discarding remain: a pin names a main
version, and a fork never starts from another fork. A check refuses to apply
once the line has a newer version, or an agent started following it, since it
measured neither.

## Versions and forks

Every saved change to a skill makes a new version, and a version is never changed
afterwards. Editing the text or the description makes one, and so do adding,
changing or removing a file, a library refresh, and an applied change from an
agent's workspace or from the [authoring assistant](authoring.md#skills), and an
update from [GitHub](#following-github). A new category alone does not, because no
agent reads it.

**History** on the skill page lists the versions, newest first. Each one says what
made it (`backfill`, `created`, `edit`, `resources`, `library`, `workspace`,
`improve`, `restore`, `catch_up`, `from_fork` or `github`) and when, and who saved it to a reader who may see the
organization's members. A version keeps its files as they were, so changing a file
later does not change an earlier version.

A skill that existed before versions has one version, v1: the text and files it
had when versioning began. Nothing before that was recorded.

**Restore** brings an earlier version back as a new version, so the history stays
complete, and the new version says which one it came from.

An edit is saved against the version the editor read. If somebody saved a newer
version in the meantime, the edit is refused instead of overwriting it.

### Forks

A fork is a named line of a skill that starts from a main version. It has its own
versions and its own latest version, so a skill can change for some agents while
main stays as it is. Until it has a version of its own, a fork serves the main
version it started from.

- A fork starts only from main. A fork of a fork is refused, so the tree is one
  level deep.
- A fork's name is unique within its skill, archived forks included.
- A fork's files are the files of the version it was made from. Files are edited
  on main only, and reach a fork when it catches up.
- **Archive** stops a fork from taking new versions. It keeps its versions and is
  never deleted. A fork older than 30 days that no run has read in that time,
  and that no agent reads in a served version or its draft, is offered for
  archiving, in the fork list and under the library's **To review** filter;
  nothing is archived automatically. A fork with no version of its own is never
  offered: it serves its base, and a run records only the version it was served.
  An older version of an agent that still reads
  an archived fork is not promoted to an environment: move the agent to another
  version, and promote the version that publishes.
- **Restore** brings an archived fork back under its own name, from **Archived
  forks** on the skill's Agents tab (`POST /skills/{id}/forks/{fork_id}/unarchive`,
  with edit access to the skill). It takes new versions again and agents can be
  moved onto it. A fork of an archived skill is restored after the skill.

### Which version an agent reads

Each agent reads a bound skill in one of three ways:

| State | What it reads |
|---|---|
| Main | The newest main version. This is every agent that names no other |
| Pinned | One main version, until somebody moves it |
| Fork | The newest version of one fork |

The choice is part of the agent's spec, in `skill_bindings`, so it is published,
promoted between environments and exported with the rest of the agent. A spec
without the field reads main for every skill, which is what every agent did before
skills had versions. Publish refuses a version the skill's main line does not have,
a fork of another skill, an archived fork and anything of another organization.
Each run records the skill versions it served, its inline specialists' included.

A new version reaches only the agents on its line. A new main version reaches the
agents on main, and a new fork version that fork's agents: their eval suites run,
the change lists the environments it goes live in, and their owners are told. A
pinned agent is reached by neither.

**The skill's agents** are those that run it: a version one of their environments
serves binds it, itself or through an inline specialist. An agent and each of its
specialists read the skill their own way, so each is a row: the page lists it with
the version it reads, how many main versions it is behind, and any environment that
reads it differently. An agent that binds the skill only in its draft is listed as
such. Agents you cannot see are counted, not named. Behind main counts the main
versions after it that changed what the skill says: restoring the same text again is
no change, and main back at the text it reads is behind by none.

**Change version** moves one agent to main, a main version or a fork, and it is a
change to the agent. Whether the agent uses the skill itself is read from its draft,
as the Builder shows it; a skill only one of its specialists binds is changed in the
Builder. With permission to publish it, the agent's newest published spec with only
that binding changed goes live as its next version, and environments move by their
usual follow and promotion rules. The draft takes the same change and keeps its
other unfinished edits, which do not go live. With permission to edit the agent
only, for an agent never published, or for one whose published version does not bind
the skill yet, the change waits in the draft, and only the new binding is checked. A
Builder already open on the agent does not see the change until it is reloaded, and
saving it before then puts the old binding back.

**Behind main.** Main moving on does not move a pinned agent or a fork: nothing
catches up by itself, because catching up costs a check on the agents it moves.
`GET /api/v1/skills/behind-main` lists the pinned agents and the forks that main has
moved past, across the organization, furthest behind first. A pinned agent is
listed by what its default environment serves, and a fork only while an agent
reads it. Skills you cannot view are left out, and pinned agents you cannot see
are counted, not named.

**Return to main** moves a fork's agents back to main's newest version, all of them
or the ones you pick, each as Change version moves it. One that cannot be moved
stays on the fork with the reason. Once nobody reads the fork, it is archived. An
agent whose environment waits for a promotion still reads the fork until it is
promoted, so the fork stays until then. On the skill page, a fork with no version of
its own offers it, and says afterwards who moved and who stayed.

**Update to main.** A pinned agent behind main is moved up with a check first:
`POST /api/v1/skills/{id}/agents/{agent_id}/update-check` asks that one agent, on its
own questions and the skill's, with the version it stays on and with main's newest
version and its files, billed to the agent; `…/update-check/estimate` prices it
first. The check needs permission to edit the skill and to read runs. It is accepted
by moving the agent: `PUT …/agents/{agent_id}/binding` with `state: main` and its
`check_id`. That move is refused when the newer version made the agent worse, when a
result that could not be measured is not acknowledged (`acknowledge_unknown`), and
when the agent was published again or main moved on since the check; it closes the
check and marks the agent checked on that version. Moving an agent without a check
stays possible, as any change of version is: the agent then reads "unknown" on its
new version, and the person who moved it answers for that. On the skill page,
**Change version** offers **Check first** for exactly this move: it runs the check
and comes back with its result, which the move then carries.

**Catch up a fork.** Main's changes reach a fork in a session. On the skill page,
a fork the page shows offers **Catch up** while main has moved past it and **Move
to main** once it has a version of its own, and the dashboard card lists the forks
main has left behind. Through the API:
`POST /api/v1/skills/{id}/forks/{fork_id}/catch-up`, priced first by
`…/catch-up/estimate`. The session merges three versions: the main version the fork
is based on, the fork's newest and main's newest. A part only one side changed
takes that side's text, and a part both changed the same way is taken once. A part
they changed differently is a conflict, and the model proposes one text for it. At
**Changes** a person can rewrite any part, the model's included
(`GET …/improvements/{run_id}/merge`, then `PATCH …/merge/description` or
`…/merge/parts/{index}`). For a file both sides changed differently, a person keeps
one side (`PATCH …/merge/files`); the model never writes a file. Each file lists
the description and size each side gives it, and opens to what each side changed
against the version both started from, read from that side's version
(`GET …/versions/{version_id}/resources/{name}`). A file over 200 KB, or one that is
not text, is offered as a download of each side instead. The check starts
only when nothing is left unsettled. It asks the fork's agents about the merge and,
unless `main_alone` is turned off when the check is priced at Changes, about main's
newest alone. That second check says whether the fork is still needed, and the
estimate prices it on a line of its own (`main_alone_usd`). It is skipped when the
merge is main's newest anyway.
Accepting makes a fork version (`catch_up`) that names the main version it took in.
From then on the fork is based on that main version, so it is no longer behind.
When main alone made no agent worse, the result also offers to drop the fork and
return its agents to main; agents main alone could not be checked on go only once you
acknowledge them (`acknowledge_unknown`).

**Move a fork to main.** The same merge goes the other way at
`…/forks/{fork_id}/to-main`. The check asks main's agents, by the
[rule](#the-rule) for every change to main. Accepting makes a main version
(`from_fork`) that names the fork version it took in, files included. The fork's
agents can then return to main.

Both are refused (400) when the fork is archived, and (409) when it has no version
of its own (its agents return to main instead) or when the merge would change nothing. They
are also refused (422) when a text is too long or repeats its lines too often to be
merged line by line in reasonable time; the changes are then brought over by hand.
Accepting is refused once main or the fork has a newer version than the merge
read, and a session whose lines moved on while it waited ends as stale: start a new
one to include the newer version.

### Archiving a skill { #archiving-a-skill }

A skill nobody uses can be archived instead of deleted
(`POST /skills/{id}/archive`, with edit access to it). Nothing is deleted: its
versions, forks, files and history are kept. While it is archived:

- agents that bind it keep the binding and do not load it, whether they read
  main, a pinned version or a fork. Their specs are not changed, and publishing
  with the binding is allowed. The Builder and the agent page say the skill is
  archived and offer **Restore** and **Unbind**;
- it is read-only. Editing it, its files and its versions, starting a check or an
  improvement session, and moving an agent to another of its versions are refused
  with "Restore it first". Reading and deleting it stay open;
- if it [follows GitHub](#while-it-follows), its branch is not read for it and no
  update is published, not even by itself. Checks resume once it is restored;
- the library, the pickers and the platform tools leave it out;
  `GET /skills?archived=true` lists the archived skills, and the library's
  **Archived** filter shows them.

Archiving cancels the skill's open improvement sessions and stops its running
checks. `GET /skills/{id}/archive-impact` says how many before you confirm, and
names the live agents that bind the skill among those you may inspect, counting
the rest. The audit entry `skill.archived` records what was cancelled.
`POST /skills/{id}/unarchive` restores the skill as it was: agents load it on
their next run. An archived skill still holds its name, so installing a gallery
skill of that name reports it as already there.

A platform update leaves an archived copy of a shipped skill as it is, and still
updates the agents that bind it. Once restored, the skill catches up with the
next platform update.

Housekeeping suggests archiving a skill no run has loaded for the skill
threshold, 60 days by default, unless an agent that binds it ran in that time.
It suggests deleting a skill archived for long once no live agent binds it, and
the delete asks for the skill's name. The library's **To review** filter lists
these skills with the forks nobody reads, and a skill's page says when a run
last loaded it. See [Housekeeping](https://vstorm-co.github.io/agenticos/governance/#housekeeping).

### Deleting a skill

A skill that an agent uses cannot be deleted. That is a skill bound by a live
agent's draft, or by a version that one of its environments serves, the agent's own
or an inline specialist's. The refusal names the agents you can see and counts the
others. A skill that nobody uses is deleted with its versions and forks.

You can also remove it from those agents and delete it in one step
(`DELETE /api/v1/skills/{id}?remove_from_agents=true`). Each agent loses the skill
from its draft, itself and in every inline specialist. Where an environment that
follows publishes serves a version that uses it, the agent's newest published
version is published again without it, as Change version does.

Either every agent loses it and the skill is deleted, or nothing changes. The whole
request is refused, naming the agents, when:

- an agent that uses it is hidden from you;
- you may not edit one of them, or may not publish one that has to be published;
- an environment that waits for promotion serves a version that uses it. Only a
  promotion moves such an environment, and that is its owner's decision.

An [organization API key](api.md#organization-api-keys) reaches a skill's versions,
forks and agents, as the table below lists.

Checks (`…/checks…` and `…/update-check`), the test set (`…/test-set`), and Improve sessions, catch-ups and
moves to main with their merges answer only a person signed in, or the Architect or
an MCP client acting for one; change proposals (`/api/v1/skill-changes`) answer only
a person in the console. A key gets `403` "API keys are not accepted on this
endpoint": each spends on someone's behalf or ends in a decision that is theirs to
make.

| Route | What it does |
|---|---|
| `GET /api/v1/skills/{id}/versions` | The versions of main, or of a fork with `?fork_id=`, newest first |
| `GET /api/v1/skills/{id}/versions/{version_id}` | One version, with its text and its list of files, each with its SHA-256 |
| `GET /api/v1/skills/{id}/versions/{version_id}/resources/{name}` | One file as that version had it |
| `POST /api/v1/skills/{id}/versions` | Saves an edit on main or on a fork, against `base_version_id` |
| `POST /api/v1/skills/{id}/versions/{version_id}/restore` | Restores a version onto its own line |
| `GET`, `POST /api/v1/skills/{id}/forks` | Lists forks, or starts one from a main version |
| `PATCH /api/v1/skills/{id}/forks/{fork_id}`, `POST …/archive`, `POST …/unarchive` | Renames a fork, archives it or restores it |
| `GET /api/v1/skills/{id}/agents` | The skill's agents, the version each reads, and how many are hidden |
| `PUT /api/v1/skills/{id}/agents/{agent_id}/binding` | Moves an agent to main, a main version or a fork |
| `GET /api/v1/skills/behind-main` | Pinned agents and forks that main has moved past, across the organization |
| `POST /api/v1/skills/{id}/forks/{fork_id}/return-to-main` | Moves a fork's agents back to main, and archives the fork once nobody reads it |
| `POST /api/v1/skills/{id}/agents/{agent_id}/update-check`, `…/estimate` | Checks main's newest version on one pinned agent, or prices that check |
| `POST /api/v1/skills/{id}/improvements/estimate`, `POST /api/v1/skills/{id}/improvements` | Prices and starts an Improve session on main or on a fork |
| `POST /api/v1/skills/{id}/improvements/{session_id}/apply`, `…/fork`, `…/discard` | Applies a session's result, with or without pinning the worse agents, forks it for the agents picked, or discards it |
| `POST /api/v1/skills/{id}/improvements/{session_id}/recheck` | Checks a result again on the line as it is now |
| `GET /api/v1/skill-improvements/awaiting` | The skill sessions waiting for a person |
| `GET /api/v1/skill-checks/awaiting` | The checks a person started, still running or waiting for a decision, on skills the caller may edit |

## Getting skills into an organization

**Write one.** Skills → New, in the UI. This is the normal path.

**The bundled library arrives automatically.** New organizations receive the
whole library, including platform-building procedures, durable work, research,
visual design, Apps and presentation skills. The Skills page marks these copies
`built-in`. They are ordinary organization-owned skills, not remote registry links.

The `built-in` badge also identifies installed copies from the shipped skill gallery, including skills attached by the starter agents. It describes their shipped origin, not whether the organization installed them automatically. Gallery installation remains opt-in and existing customizations remain editable.

Existing installations receive new built-ins when their shipped agents refresh
on opening the console; creating an agent from the default starter also performs
this synchronization. No manual seed command is required. Untouched copies are
updated with their resources; edited or untracked differing copies stay unchanged.
Installation receipts preserve deliberate deletion, so automatic refresh does not
restore retired skills. The explicit seed command can restore them when requested.
The skills listing itself remains read-only.

The skills page also marks the skills the [AI Architect](https://vstorm-co.github.io/agenticos/console/) binds with an
`Architect` badge, because editing one changes how the Architect works.

AgenticOS, Architect and new default agents bind the platform skills by default:
`platform-agents`, `platform-workflows`, `platform-automation`, `durable-work`, `document-production`, `research-and-evidence`.

The optional `platform-tables`, `platform-context`, `platform-skills` and gallery API guides remain available in the library, but are no longer default bindings. Ordinary MCP reads and edits do not require loading a skill. Current tool descriptions own operation names, parameters and permissions; skills add design judgment and verification methods. Detailed visual recipes are resources loaded only when needed.

They also bind the App, visual and presentation procedures, including storyline
and review. Skills load progressively: names and descriptions first, bodies and
resources only when relevant. Skills teach methods; they do not grant tools,
accounts or a local compiler. Architect also ships with Apps and Charts tools.

Default-agent refresh preserves customized fields independently, including prompt,
tools and skill bindings. Changing only a model does not prevent the remaining
untouched defaults from updating. New defaults apply to newly created agents;
existing user-authored agents are not rewritten.

Platform MCP can discover/create/edit Context files, bind their `context_ids` to
an agent draft, and read/edit skills or add text resources. Context supports
`inject` for standing prompt material and `link` for on-demand reading. Editing a
bound file takes effect on the next run; changing a draft binding still requires
publication. Resource writes keep normal permissions and approval gates.

Editing a
skill, adding a resource to it and editing a Context file always ask the person
first: every agent on the skill's line, or bound to the file, reads the change on
its next run. A binding may set editing a skill or a Context file to run freely
in a conversation with the person ([how](mcp.md)); AgenticOS does, and confirms
in chat first unless the person clearly asked for that change.

The document-production skill includes LaTeX starter sources and a build/render
procedure. HTML Apps and browser decks remain distinct from compiled PDF or
editable PPTX files. The agent must verify the actual compiler, generator and
renderer available, and report a missing build or visual check honestly.

The seed command does the same from a terminal, for scripted setups:

```bash
uv run agenticos cmd seed-skills                    # every organization
uv run agenticos cmd seed-skills --org <org-id>     # one
uv run agenticos cmd seed-skills --dry-run          # say what would happen, do nothing
uv run agenticos cmd seed-skills --replace          # also overwrite copies edited here
```

It installs what is missing and **refreshes what nobody has edited**. Every copy
records which bundled version it was written from, so when a release improves a
bundled skill, an organization's untouched copy is replaced with the new one —
files and all, as a new version, with a `skill.refreshed` audit entry. Unless
agents follow it: then the bundled version waits under Skills as a change, and
goes live once a [check on those agents](#checking-a-change-on-every-agent)
allows it.

A copy edited here is left exactly as it is, so an edited refund policy survives a
reseed; `--replace` is the one way to take the bundled version over such edits,
and the audit entry says it did. A copy made before versions were recorded and
different from the bundled one is reported and left alone too, since nothing can
tell whether it was edited.

An [archived](#archiving-a-skill) copy is left alone too, even with `--replace`.
Once it is restored, the command refreshes it like any other copy, without waiting
for the next platform update.

The command prints what it did with each skill, and `--dry-run` prints the same
plan without writing.

`e2e/seed.setup.ts` also creates one through the UI, which is what the E2E suite
asserts against.

### The gallery — seventy more, and none of them arrive uninvited

**Skills → Skill gallery** opens a catalog of ready-made skills grouped by
industry: healthcare, finance and insurance, e-commerce and print on demand,
software teams, public sector and utilities, legal and professional services,
manufacturing and logistics. Ten each.

Pick an industry, then install one skill or the whole shelf. From that moment it
is an ordinary skill the organization owns and edits, exactly like a bundled one.
**Preview** reads a skill's instructions and the files it comes with before you
install it, and **Installed** opens the organization's own copy.

!!! info "The gallery is opt-in, and that is the whole difference"

    The bundled library lives in `app/core/catalog/skills/` and is copied into
    **every** organization automatically. The gallery lives in
    `app/core/catalog/skill_gallery/` and is copied into **none** — it is read by
    the same parser, from a second directory, and never seeded.

    Seventy industry skills in the first directory would have been seventy rows
    nobody asked for, in every tenant, on the next deploy.

Installing a shelf where you already have one of its skills installs the rest and
leaves that one alone: an existing name is skipped rather than overwritten, and
the request answers with what it installed, what it skipped, and any key this
deployment does not ship.

Adding to the gallery is the same as adding a bundled skill — a folder with a
`SKILL.md`, under the industry it belongs to — with one extra rule: **its name
must not collide with a bundled skill or another gallery skill,** and it is the
folder's own name. Installing matches on name, so a collision would silently skip
forever. A test reads all seventy and fails on either.

### Seeding copies

A seeded skill is an ordinary skill owned by the organization, editable from the
moment the organization exists. It is a **copy**, not a link.

That is deliberate. The point of a skill is that a support lead can fix the refund
policy without a deploy, and a live link back to the repository's copy would take
exactly that away — the organization would be reading a file only an engineer can
change.

Editing and deleting are both final in the ordinary way. Disabling is still there
for a skill an organization wants to keep but not run — every agent respects it —
but it is no longer the only way to be rid of a built-in.

### Why the library is bundled and not fetched

Adding a skill to the shipped library or the gallery is a deploy.

An organization that wants somebody else's skills
[follows their repository](#following-github), and one of its own people reads what
arrives. These two reach organizations where nobody has read them yet, so each folder in
`app/core/catalog/skills/` and `app/core/catalog/skill_gallery/` is the same small
promise the [MCP catalog](mcp.md#the-catalog) makes: somebody looked at it.

## A skill's page

Open a skill from the list to see its page. It has four tabs.

**Agents** lists every agent that uses the skill, and the version it is served:

- `v12 · main` - the agent follows main and gets each new version at once.
- `v9 · pinned · 3 behind main` - the agent stays on an older main version.
- `Fork "Returns" · from v7 · 2 changes` - the agent uses a fork: a line of
  versions with changes of its own, started from one main version.

An environment that serves a different version is named under the agent, and an
inline specialist that binds the skill has a row of its own - see
[Which version an agent reads](#which-version-an-agent-reads). An agent that binds
the skill only in its draft is marked **Only in the draft** and follows no line.
Agents you cannot see are counted, not named. The chips above the table show
everyone, the agents on main, the pinned ones, one fork, or the agents only in a
draft, so their counts add up to everyone. A fork you pick there is also the line
that History lists and Edit saves to.

Each row says whether a
[check](#checking-a-change-on-every-agent) measured the version the agent serves,
and how it did. A version no check measured is **unknown** where a change reached
the agent unchecked - its answers used an earlier version - and **not checked yet**
where the agent never answered with another.

Under it, **Test questions** counts the skill's own
[test questions](#what-a-check-asks) and links to their dataset, or starts them.
A skill no agent uses offers **Add to an agent** in place of the table.

Under the table, a reader who may view runs sees how often each agent opened the
skill in the last 30 days: one chart by day, overlaying the agents you pick from
the list above it, each in its own colour, then a table of each agent's loads, the
files it read and when it last used the skill. Runs of evals and of the Builder's
test panel are not counted.

**Change version** moves one agent to main, to a pinned main version, or to a fork,
as [Which version an agent reads](#which-version-an-agent-reads) describes: what
goes live, what waits in the draft, and what is changed in the Builder. A version
other than the one the agent serves now, that no check measured on it and that
it has not answered with before, has not been checked there, so you confirm that
first, or press **Check first** when the move is a pinned agent's to main's newest
version; one a check did measure says how it did. The dialog also says when the agent would stop getting new main versions, and
dates each main version it offers to pin, with a link to what it changed. The
control is shown to people who may edit the agent.

**Content** shows what the line chosen serves now - its description, instructions
and files - read without opening the editor.

**History** lists the chosen line's versions, newest first: where each came from
(an edit, a file change, the library, an agent's workspace, Improve or a restore),
who made it and when. **Show changes** compares the description and instructions
with the version before - for a fork's first version, its base on main - and names
the files added, removed or changed. **Restore** brings an earlier version back as
the newest on its own line, and the agents following that line get it at once. A
fork numbers its versions from 1 like main, so they carry its name - "Returns v2" -
and main's history marks the version each fork starts from.

Under the versions, a reader who may view runs sees the line's **Improve
sessions**: when each ran and who started it, how it ended - applied as a version,
a fork, discarded, expired - and what it cost. **Continue** opens a session still
waiting on you; **Open** reads a finished one. A version a session applied links
back to it.

**Edit** saves a new version on the line on screen. On main, the agents following
main get it at once; pinned agents and forks keep their version. A changed text is
not saved at the first press: the dialog names the agents it reaches on their next
run, and offers **Check on agents first**, which checks the unsaved text on them
and applies it from the result, beside saving it now. If somebody saves the line
meanwhile, the check is refused and your text stays in the editor. Files and the
category belong to main, so editing a fork changes only its description and
instructions. Restore and Change version are shown only to people who may make
that change; anybody else opens the skill read-only.

**New fork** starts a fork from main's newest version, under a name you give it,
and can move agents onto it at once, each as a Change version. The fork reads the
same as its base until it is edited.

**Delete**, beside Edit in the page header, deletes the skill with its versions and
forks. While agents use it, the dialog names them. If you may change every one of
them, it offers **Remove from N agents and delete**, which lists them again for a
second confirmation. It then takes the skill off each agent and deletes it. If some
of the agents are ones you may not change or cannot see, it says so and offers no
delete: remove the skill from those agents in the Builder first, or ask someone who
may. An environment that waits for promotion and still serves the skill is named
too, since only a promotion moves it.

### Improving a skill { #improving-a-skill }

**Improve** on a skill's page opens a session for the line on screen - main, or the
fork picked in the chips - in the same five steps as [improving an agent](authoring.md#the-improve-wizard):
Understand, Changes, Check, Result and Accept. It stops for you after Understand,
after Changes and at the result, and changes nothing until you accept.

A step that cannot run - its helper archived or out of reach, or the evidence it
was handed gone - fails with the reason on the session, and **Retry this step
within the spending limit** runs it again, as whoever retries it, once that is
fixed. A step past the spending limit stops on its budget. Neither is asked again
on its own.

A proposed change to the skill's description shows the old and the new
description, as a change to its text does. A change with no text to show is left
out, and a chosen one is refused before it is checked.

A session opened from an agent's Improve starts from the problems that session
reported. Only a problem that quotes a line of the skill stating the wrong value
or rule takes the agent's criteria with it; where the skill is only silent the
problem is advice, and the agent stays held to those criteria - see [When the
fault is in a skill](authoring.md#when-the-fault-is-in-a-skill). A problem
quoting an answer this session's check will grade is not handed over, and is
counted instead.

What a session writes - each problem's title and summary, and the text it
proposes - is drawn from every answer the person it runs as could read (its
starter, or whoever took its latest step), and everyone who may read the session (`runs:view` and access to the skill) reads it. Only quotes
and agent names follow the reader's own access: a quote from an agent they
cannot see, and that agent's name, are counted instead of shown.

Its start says how many rated-down or failed answers it reads, and how many agents
the line serves. It also says what
it costs to the first proposal and each attempt after it. The spending limit is
filled in to cover the first proposal and every attempt the session may make, and
caps the whole session. Before the changes
are checked, Next step names every agent of the line the check runs on, and the
ones it cannot, with the reason - no test questions, no permission to run it, no
budget left, no published version, or a run that could not grade every answer.
Agents you cannot see are counted.

The result opens with a bar that counts the agents that came out better, with no
change, worse, or not known. Under it is a row for each agent: better, better on
criteria, no change, within noise, worse on criteria, worse or unknown, with the agents to look at first on top. Each row
has a small bar of the questions it fixed against the ones it broke.

A whole row opens to its details, by a click anywhere on it or by Enter or Space:
for each set of questions it was asked - the skill's own, its own set or a sample of
it - how many came out better, the same, worse or not known, with a link to that
run, and whether it was checked only on the skill's questions. A row you have
opened is marked **Seen**.

Above the rows, **Left to look at** counts the worse and unknown agents you have not
opened yet. Each count on the bar filters the rows to its agents, a search box finds
an agent by name, and **Only the ones not looked at** hides those you have opened.

The rows are grouped by how they came out: the worse ones first, the most broken
on top, then the unknown ones by why they could not be checked - with a way to add
test questions when that is the reason - then those still being checked, no change
and better. From eight agents on, no change and better start folded, counted until
you open them.

What Accept offers comes from the result:

- **Nobody worse** and somebody better: apply it as the line's next version.
- **Somebody worse:** apply it and keep those agents pinned on the version they
  have, improve it further, or discard it. On a fork only improving further and
  discarding are offered, since a fork cannot be pinned.
- **Nobody better:** the result still waits for your decision, offering **Improve
  further** and **Discard**, and on main **Save as a fork**.
- **Whatever the result**, on main, **Save as a fork** makes a fork with the
  change: name it and pick the agents that move onto it - the ones it helped to
  begin with, others, or none. A fork is never forked again.
- **Unknown agents** have to be acknowledged before anything is applied. **Add
  test questions** beside them writes the skill's own questions from answers
  where agents loaded it, so they can be checked next time.

Each decision names the check the person reviewed - its `check_id` and
`result_hash`, or the main-alone check's for returning to main - and is refused
with `409` when the session holds another result, or a review judged it again:
read the session again and review it.

When the line gets a new version, or its agents change, after the check, the
result no longer holds and offers **Check again** in place of applying: the same
chosen changes, measured on the line as it is now, at a price shown first.
Discarding stays offered; improving further needs the changes checked again first. A line that moves while the session
waits at Changes is priced again: Next step checks the changes on the newest
version.

#### Searching variants of a skill { #searching-variants-of-a-skill }

A session can search many versions of the skill's body in place of one proposal
per attempt, as [an agent's session can](authoring.md#searching-many-variants).
Choose **Search variants** at the start, or post `mode: "search"`, `search`
settings and an optional `search_agent_id` to the estimate and the start. A
search changes only the body: the description and the files stay as they are, so
a quick check is enough.

A skill's own test questions are all kept aside for its check, so the search learns
from one agent of the line: the one you pick, by default the one that used the skill
most. Its published version, the one the check runs, answers each variant on the
training questions of the dataset its check uses. That dataset's questions kept
aside, every other agent's questions and the skill's test set stay unseen until the
check.

The start lists every agent you can see with its uses and training questions. One
with fewer than ten, that you cannot run, or whose dataset you cannot run is listed
with the reason and cannot be picked; the API answers `422` on `mode` for too few
questions. A body longer than 60,000 characters cannot be searched, since every
variant rewrites all of it; the API answers `400` on `mode`.

The search runs after **Understand**, so the session still needs rated-down or
failed answers to start. Its budget, its limits, how it ends and **Bring to
Changes instead** work as for an agent, and its winner comes to **Changes** as
edits to the body, checked on every agent of the line.

What the search spends - its answers, their grading and the helper's proposals - is
kept on the attempt apart from the check's cost and counts toward the session's
limit. An answer whose cost cannot be read counts at the most it was allowed. A
later attempt searches again with the same agent and is priced at the search budget.

The search stops as stale when its agent publishes another version or leaves the
line, or when the dataset's grading changes. When whoever took the step can no
longer run the agent or its dataset, it stops for lack of access, and the same step
runs again once the access is back. Only someone who could start it -
with edit access to the skill, `runs:view` and the right to run the agent and its
dataset - reads the variants' text; anyone else sees the counts, and an agent they
cannot see is not named.

The [Architect](https://vstorm-co.github.io/agenticos/console/#the-assistant) reads a skill's agents, versions and
sessions, and the pinned agents and forks main has moved past. It starts a
session, runs or retries a step, accepts a result, ends a session, moves an agent
to another version or catches a pinned agent or a fork up with main only when you
ask, each through an approval card.

## Skills or knowledge?

They answer different questions, and the difference matters when an agent gets the
wrong one.

|  | Skills | [Knowledge](https://vstorm-co.github.io/agenticos/file-processing/) |
| --- | --- | --- |
| Contains | Procedure — how we do this | Documents — what we know |
| Written by | A person, deliberately | Ingested in bulk |
| Retrieved by | The model choosing a name | Semantic search over chunks |
| Cites | Nothing; it _is_ the instruction | The passage and its source |
| Scale | Tens | Thousands of documents |

!!! example "Which is which"

    "Refunds over £500 need a manager" is a **skill**. The signed contract that
    says so is **knowledge**.

    An agent handling refunds usually wants both, and the two capabilities compose
    — `skills` for the procedure, `knowledge` for the evidence.

## Access

Skills are organization-scoped resources, governed like agents and collections:
visibility plus per-row grants on top of the role. See
[Permissions](https://vstorm-co.github.io/agenticos/permissions/#layer-3-visibility-and-grants).

!!! important "Binding a skill lends it"

    Every run of the agent reads the body and the files, whoever ran it — so
    publishing requires the **publisher** to hold `skills:view` on that row.

That check goes through `resolve_access`, so a grant counts: a member who was
shared one skill can bind it without being promoted.

A skill they cannot reach is refused as `Skill not found: <id>`, worded identically
to an id that does not exist. Skills are bound by UUID from the API and from a
hand-edited draft, not only picked from the Builder's list, and a refusal that read
differently would map the organization's private skills one guess at a time.

The same check runs on an
[inline specialist's](concepts.md#delegate-vs-inline-specialist) `skill_ids`,
reported with the specialist's name.

At run time nothing is re-checked. The frozen spec's skills are resolved inside the
run's organization and handed to the agent — the rule collections and delegates
already follow, that
[the reference is checked once, at publish](https://vstorm-co.github.io/agenticos/permissions/#delegation-is-not-a-privilege-boundary).

The alternative is worse in two specific ways:

- Every context with no subject — an API key, an embedded widget, a channel message
  — is refused by `resolve_access` by design, so a per-runner check would strip
  every skill from exactly those surfaces.
- Where there _is_ a subject, one published version would give a member — whose
  role reaches shared skills only — thinner instructions than it gives a builder,
  with the difference visible nowhere.

Skills have no separate enabled switch: an agent can use the skills bound to it.
Remove a binding and publish the agent to stop using that skill.

A bound skill that is deleted after publish, or whose pinned version or followed
fork is deleted, does not fail the run. The agent answers without it, and its
instructions say which skill is missing and why, so it tells the person rather
than improvising the procedure. In chat, a notice says the same. It names the
skill only to a person who may view it; anyone else reads that a skill of the
agent is unavailable, and why. API, widget and channel runs get the instructions
and a `bound_skill_unavailable` log entry. Publish the agent again to remove the
binding, or bind another version.

## Recap

- A skill is **procedure**, written by a person, and loaded only when the model
  decides its _description_ is relevant — discovery costs a line per skill, and
  the body costs nothing until it is opened.
- In a workspace a skill is also **files**, which is what makes its scripts runnable.
- An agent **proposes** an edit; a person applies it, once, and the decision is
  final.
- Binding a skill **lends** it, so the publisher must be able to see it — and
  nothing is re-checked at run time.
- The **gallery** is seventy ready-made skills by industry, installed on request —
  unlike the bundled library, which arrives on its own.
- A skill can **follow** a folder of a public GitHub repository. Its updates wait for
  a person to approve the exact commit.

### Proposing a new skill { #proposing-a-new-skill }

The assistant can propose **Worth creating a skill** when a reusable procedure appears in at least three distinct evidence answers. Each supporting passage must occur in the answer itself; reader comments alone do not establish a repeated procedure. The card shows its name, description, full body, rationale and verified evidence. A check binds a temporary skill to the candidate only: no skill row or published version is created.

**Accept** creates the private skill and binds it to the agent's draft in the same transaction. It requires `skills:create` as well as edit access to the agent. Without creation permission the proposal remains readable and testable, but Accept explains why it is disabled. **Dismiss** creates nothing. **Undo** removes the binding and keeps the independent skill; accepting again reuses it only while its name and body still match. Skills contain written know-how and grant no tools. Additional tool access needs separate policy-checked proposals, with writing tools requiring approval.

A procedure drawn from fewer than three distinct answers is not proposed as a suggestion. It is listed with its full text under **more ideas need your decision**. **Create skill** opens a preview: the name, description and body can be edited, and a warning says how many answers it is based on. **Create skill** in the preview creates the skill in the library and binds it to the agent's draft, never to a published version. It needs the same permissions as Accept and makes no model call. A second click returns the skill already created.

The estimate reserves the full proposed body for each candidate answer and its confirming reruns, in addition to the historical per-answer price.

## Design resources for Apps and Visuals { #design-resources }

`artifact-pages` guides reusable Apps, evidence-led reports, decision workbenches and browser presentations. `visual-design` guides interactive explanations, comparisons, diagrams and original procedural graphics. Both choose composition, style and interactions for school, play or work rather than applying one dashboard to every subject. Detailed playbooks and complete HTML examples are loaded only when needed.

The examples include an evidence filter, editable decision criteria, a transparent cost comparison, a reproducible generative field and a keyboard-operated slide deck with overview, four visual themes and a complete print layout. Example data and assumptions are labelled. Controls, error states, reset, phone layouts and reduced motion are part of verification.

Apps can export a published HTML/Markdown page or browser presentation through `export_artifact`. The operator must configure `ARTIFACT_RENDER_CDP_URL` and install the `browser` extra; the agent needs a workspace to save the real PDF. Exports use the same access and audience rules as App previews and refuse unavailable bound data. A file is limited to 50 pages and 20 MB and gets a unique filename. Inspect the PDF, including page breaks and all slides. This does not introduce a PowerPoint format.

Chat can embed interactive content. Mattermost and other text channels receive an authorized App link, a rendered image where supported, or a requested PDF through file delivery; HTML does not execute inside those messages. Posting a link does not grant public access. Existing installations receive these resources through the normal library refresh: untouched copies update, followed skills wait for their check, and customized copies remain protected.

Bundled platform skills and the skills shipped with the AI Architect can be read and used through normal resource access, but changing their content, files, versions or forks, deleting them, or claiming their reserved name requires organization-wide agent edit authority (Owner/Admin in the built-in roles). A skill edit grant does not bypass this protection. Ordinary organization skills retain their existing ownership and sharing rules.
