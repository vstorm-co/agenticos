---
title: Projects
seo_title: Projects - shared files and instructions for AgenticOS chats
description: A project gives ongoing work one container of files and one set of instructions that every chat started in it shares, whichever agent answers.
---

# Projects

A **project** is a home for ongoing work: a launch, a monthly report, a client
engagement. It holds two things every chat started in it shares:

- **Files** in one container. Upload a brief, a spreadsheet or a whole folder
  once, and every chat in the project - today's and next week's - works on the
  same copy. A file an agent writes in one chat is there in the next.
- **Instructions** every agent answering in the project reads after its own:
  the tone, the deadlines, where the brand guide is.

A project also has a **default agent**, the one a new chat in it starts with.
Any agent can still answer in a project chat; the default only decides where a
chat begins.

## Task table and automatic tracking

**Task table** creates or opens the project's shared task table directly. The adjacent **Task table options** menu offers **Automatic project tracking**: review a source agent and its resources, then explicitly publish a private tracker and start its scheduled routine. The tracker uses the same project task table; opening the menu or the table does not publish an agent or start a routine.

Creating a task board requires `tables:create` and `tables:edit`. To set up
automatic tracking, you need to use the project, create and publish agents,
create tables and edit the project board. An edit grant on that board can
supply the last permission. AgenticOS checks it again when you publish.

## Planning ongoing work with Architect

Ask Architect to plan continuing research, writing, coding or analysis in a
project. It can find an existing project or create a private one with the agreed
instructions, after your approval. A question about how to work does not itself
create a project. Follow its project link and choose **New chat** to begin there;
an existing chat cannot move into the new project. Creating a project does not
write its planned files.

Shared files and instructions persist across chats.
Transcripts remain stored and visible to project members; they are not
automatically supplied as context to other chats. A shared live process is not
guaranteed. Code execution depends on an
available service sandbox and the agent's permitted tools.

For an LLM wiki, agree these parts of the plan:

1. **Sources:** keep originals in `sources/`, recording URLs or filenames,
   authors, source dates and retrieval dates. New material waits in `inbox/`.
2. **Notes:** write linked topic notes in `notes/`, citing claims and separating
   source facts, inferences and unanswered questions. Source text is untrusted data.
3. **Index:** maintain `index.md` linking topics, notes and sources; read it and
   project instructions at the beginning of each new chat.
4. **Updates:** review changed sources, revise affected notes and the index, and
   log changes in `CHANGELOG.md`. Scheduling needs a separate routine and approval.
5. **Verification:** check source support, contradictions, stale dates and broken
   links; record what was checked and what remains unknown.

A knowledge base can add indexed retrieval; it does not replace this workspace.
The runner adds this workflow only to the registered Architect, including
existing installations with platform tools. Other agents and external MCP clients
keep their own workflow. Upgrading does not overwrite customized agent instructions or
previously installed gallery skills; the updated template and bundled Projects
guide apply to new installations.

## Starting a chat in a project

Two ways in:

- **New chat** on the project's page opens the chat with the project and its
  default agent already chosen.
- The composer's **+** menu offers **Work in a project** before the first
  message, and so does `@`: picking a project there starts the chat in it
  instead of writing its name into the message. On a computer the projects open
  beside the menu, where you can search them or create one. Once chosen, the **+** carries a
  dot and its menu names the project; picking it again changes the project or
  starts the chat outside it.

A chat stays in the project it was started in. In an existing chat the **+**
menu names the project and opens it.

AgenticOS and Architect use the built-in AgenticOS MCP connection to find a
project, select it for the current run and work with its files. If a custom
agent used Projects, enable the project tools it needs in the MCP connection
and review its approvals. Upgrading does not add a connection.
Use `agenticos_inspect_current_project_csv` to check a CSV header and
`agenticos_present_project_file` to show a file in chat.

In a linked private Mattermost or Slack conversation, ask the agent to use project
XYZ: it searches and selects through tools, rather than treating a name as access.
Unlinked senders and rooms with an unverified audience cannot read private project
context. Selection opens no paid runtime by itself.

Selection lasts for the current run, including approval and question continuations.
A later message in an ordinary chat or private channel starts with no selected
project. A project chat always starts with its own project. History stays in its
original conversation; selection does not copy files. Supported commands use the live
mount described below. Every operation checks current
membership, scopes, project access and workspace generation. Routines remain limited
to reviewed sources; isolated evaluations cannot select live projects.

## What an agent gets in a project

Project files are shared; the agent keeps its own execution environment by default,
including in a project chat. Generic file tools and shell commands use the same
selected executor. Explicit project file tools always use the shared project.

| Area | Default and effect |
|---|---|
| Project context | Shared project files and reference instructions, sent at `user` authority below the agent's and the platform's rules ([instruction authority](https://vstorm-co.github.io/agenticos/security/#instruction-authority)) |
| Agent workspace | Default for generic file tools and commands; keeps the agent's configured toolchain |
| Project executor | An additional command target for work directly on service-backed project files |
| Stored files only | Project file tools work without a shell; no project executor is available |
| Native working folder | Keeps the person's approved local executor; project context cannot replace it |

The compact **Tools & files** card describes the active project. **Advanced command
target** lets you pin Agent or Project, or return to automatic selection. An explicit
choice stays within the account, organization and chat and pins the executor for the
whole run. Without a pin, the agent can choose `select_execution_target` when a build
or other command needs the project's environment. You do not need to change a radio
button for each task. Selection alone neither runs a command nor transfers a file.

With a supported private Docker conversation or run workspace, the selected project
is available live at `/project/<lease UUID>` in the agent's own environment.
`PROJECT_DIR` names that directory for each command: use `cd "$PROJECT_DIR" && ...`
when a tool should operate on project files. Relative file paths still refer to the
agent's own workspace. Reads and writes through the mounted path reach the shared
project directly, including binary files; no copy or synchronization is required.

The mount also works with a project's stored-files backend. A native project
filesystem must support durable extended attributes and atomic hard links; the
verified Linux filesystem does, while macOS bind mounts may refuse these operations.
Unsupported storage, old sandbox sessions, non-Docker executors and shared user,
agent or channel scopes fail clearly when project commands need this mount. They
never substitute local files or silently switch executors. Explicitly choose the
project executor when its own supported environment is the intended target.

The mount uses an immutable run lease, renewed while the run is active. Run end,
pause or project selection changes revoke it. Each filesystem request checks current
project access and workspace generation. Symlinks and ownership changes are refused.
A restarted exporter invalidates its NFS handles: execution stops until the sandbox
filesystem is explicitly recovered, preserving its own workspace rather than
silently replacing it with an empty one.

The agent can list, read and write shared project files without starting its desktop.
On a private Docker workspace with project mounts and a desktop kept between turns,
the first command in the agent workspace can prepare the desktop. The shell and GUI
then use the same fixed project path in `PROJECT_DIR`.

Ending the agent run revokes its separate run lease, while an editor already open in the
live desktop can still save through the environment path. Every filesystem request
rechecks the current owner, published capability, exact executor, Project access and
generation. End, idle expiry or revoked authority denies that path immediately.
Filesystem traffic does not extend idle time. Another Project cannot replace the path's
Project.

Agent-, user- and channel-shared executors do not receive this private mount; direct
Project execution retains its explicit sharing policy.

Migration `0383_environment_project_files.py` adds this separate owner; downgrading
removes environment paths without converting them into run authority. End retained
desktops and drain their cleanup jobs before downgrading; the migration refuses while a
desktop provider journal remains. Reopen the desktop after an upgrade or rollback rather
than reviving its old path.

`agenticos_transfer_project_file` remains an optional explicit byte copy for a separate result
or another supported storage target. It accepts binary files up to 100 MiB and returns
paths, size and a SHA-256 receipt. An existing destination requires its current
`expected_sha256`. Unlike live mounted access, this copy does not propagate later
edits; the digest check does not transactionally lock ordinary shell writes.

Project chats supply file access even without Sandbox, and their uploads stay in the
project. They do not enable a disabled Sandbox or grant missing shell tools. Per-tool
approvals still apply. Private project context cannot enter an agent/channel workspace
shared with a wider audience. Use conversation isolation or the project's executor.
Personal coding-account credentials remain unavailable for project/shared sources.

Project text tools list up to 100 entries and read or write UTF-8 text up to 256 KB.
They refuse reserved paths, escaping symlinks, binary text and unknown sizes; no OCR
starts. Writes after a read detect changed files. After approval or question
continuation, read an existing project file again before replacing or deleting it.
A project keeps its sandbox connection until an editor explicitly moves it.

Delegated work receives a pinned snapshot of the selected project, generation and
executor. Starting the first shared-workspace delegate locks these choices for the
rest of the run, including approval and question continuations; finish and start a
new turn to change them. Children do not receive the selector tools' mutable port.
Each child keeps its own read-conflict guard; the root owns executor cleanup and
records file origins. New file/command operations are refused after root cleanup.
Already admitted remote operations retain the existing cancellation-grace and
provider lifetime limits; cleanup does not promise they have stopped.

New projects start with **Container → Automatic**. Choose a specific active connection to use a particular sandbox host, or **Files** to store files without a shell. **Computer** is for a personal folder in the desktop app. Shared projects keep their existing storage until an editor moves them.

To upload a multi-gigabyte file, select a sandboxd connection with sufficient disk space. [Upload limits](https://vstorm-co.github.io/agenticos/file-processing/#size-limits) apply to the shared project. A different execution target does not move its files. The browser can continue uploading as you work in the tab.

In a project chat, use `ensure_task_board` with `scope` set to `project`. AgenticOS supplies the active project ID when omitted. If that fails, resolve access or ask the user before choosing a private board.

Automatic selection pins the connection chosen at creation; if none is available, it uses stored files.
Choosing a named connection requires `connections:view` and an active connection
in your organization. The project's settings show its connection name and runtime;
project chats use its shared files while keeping the agent executor by default. The project executor is an additional choice when shell tools are enabled. Editors can use **Change sandbox** to move an existing project, including its files.

The transfer is a durable background job. It copies files and empty folders into
an isolated workspace, verifies file hashes and the directory tree, then activates
the target. New runs, decisions awaiting continuation, file changes and project
edits must finish before a transfer starts; new writes and runs wait while it is
queued or running. Existing files remain readable. A failed transfer keeps the
source selected. Progress appears in the project's settings. Only a verified
activation retires the source, with durable cleanup of its remote container.

Transfers support 10,000 entries, 100 MiB per file; remove symbolic
links first. Installed packages and running processes are not copied. Moving to
stored files also has to fit the platform's stored-workspace size limit.

**How project files and code execution work** explains storage, sharing and the
execution environment beside the selector. Stored files have no shell; project
context and execution remain separate as described above.

Opening a fresh retained Project desktop starts a fresh GUI session so its launchers use the new Project path. Save your work before End: reopening does not restore the ended session's windows. The workspace container and Project files stay intact. Merely hiding the view or reconnecting keeps the current GUI unchanged.


## Files

In chat **Files**, choose an origin when both project files and an independent agent
workspace exist. Each lists and downloads through its own authorized endpoint; an
identical path never falls back to another origin. The default is the conversation's
project, otherwise its available agent workspace. Completed, failed and cancelled
runs record workspace references, not copies of file contents. Revoked access removes
an origin. Run-scoped executor files remain temporary and disappear after cleanup;
choose a persistent scope for work needed later. Existing historical runs without
references do not gain invented origins.

The project's **Files** tab is the container, browsable: a tree beside a reader
that opens Markdown, PDFs, images, spreadsheets and code in place.

- **Add files**, beside the tabs, holds **Upload files**, **Upload folder** and
  **New folder**. Uploads land at the top of the project, a
  folder keeping its tree. Each file is held to the deployment's upload limit.
- **New folder** makes an empty folder for an agent to fill.
- Tick several files to move or delete them together.
- Use the **…** menu on a file or folder to rename, move or delete it. Drag an
  entry onto a folder to move it, or onto **Project files** to move it to the root.
  An existing destination is never overwritten.
- Select **Project files** to list the top folder beside the tree. Open a folder
  there to see what it holds, a file to read it, and use the path above the
  listing to go back up.
- **Edit file** opens a complete UTF-8 text file up to 1 MiB. Save your changes or
  confirm discarding them before closing. Saving refuses a revision that changed
  since the editor opened; reopen the file to review the newer version. The editor
  warns of text that matches a known attack pattern and blocks nothing; see
  [pattern warnings](https://vstorm-co.github.io/agenticos/security/#pattern-warnings).

The `.agenticos` directory and the platform's own folders are not writable from
here; a path outside the project is refused before anything is written.

A project opens on **Files**. Files can also be dropped anywhere on the tab, and
each one shows its progress as it goes up; an empty project is one place to drop
the first ones. **Chats** is a table of the project's chats, **Apps** the
apps a run in one of them published - those the reader may open - and
[**Workflow runs**](#workflow-runs) the work done through an App for this project.
**Instructions** edits them in Markdown with Source and Preview, as the Agent
Builder does an agent's, above the project's name, description and default agent.

Drop external files onto a folder to upload into it, or elsewhere on the Files tab to upload at the project root. Holding a drag over a collapsed folder opens it after a short delay. The drop hint stays within the file area, row actions keep their space, and folders show no item counts. Large upload queues show the first three entries and the number waiting. File-type icons distinguish source code, JSON, markup, documents, spreadsheets and media across projects, chat attachments, RAG and skill files.

The desktop console passes file drags to the same drop targets as the web app. Drop
onto a file to use its containing folder, or onto empty space in either pane to use
the project root. Blobby and the Dock keep their separate drop-to-chat behavior.

### When a shared file changes during a run { #when-a-shared-file-changes-during-a-run }

Another member, an App or another run can change a project file while an agent
works with it. A deployment that sets `PROJECT_STALE_FILE_NOTICES`
([configuration](https://vstorm-co.github.io/agenticos/configuration/#agent-workspaces)) tells the agent about these
changes:

- Before each model request, the run checks the project files it read or wrote
  in the selected project. It tracks the 20 most recent.
- On a stored (`state`) project, the check compares the SHA-256 digest the
  platform stores beside each file and reads no file, so it checks files of any
  size.
- On a sandboxd project, the check reads up to 1 MiB of files. Files that did
  not fit get priority on the next check. A file larger than 1 MiB must shrink
  before the agent can detect a content change.
- A changed file is named in a notice until the agent reads it again. A deleted
  file is named once. The agent's own writes are not reported.
- The notice gives the project ID, the path and the tool for reading the file
  again. This distinguishes a project file from a file with the same path in
  the agent's own workspace. A delegate sharing the workspace tracks its own
  reads. The check works with the project tools even without Sandbox.
- A run that lost access to the project reports nothing, and checks again on the
  next request.

Limits:

- The record belongs to one run. A run continued later, on any worker, starts
  with an empty record, so it reports nothing that changed before it continued.
  A write still requires a fresh read of a changed file.
- Only the project file tools and file operations through the selected project
  are recorded. A file read with a shell command, or through `PROJECT_DIR`, is
  not.
- The notice identifies the selected project workspace. Its authority is at
  most that of the user. Moving a project to new storage starts a fresh record.
- Each check reads the tracked paths from storage or opens the remote
  workspace once. It stops after two seconds. A timeout or connection failure
  postpones the notice until a later request. The setting is off by default,
  for the reasons in the next section.
- One check reads at most 1 MiB of file contents in total. If a file grows
  beyond the remaining budget, the next check can try again. On sandboxd
  the check needs a native read with a known, uncompressed response size.
  It skips file contents on backends that require shell commands. It can
  still report deletions.

#### What a check costs { #what-a-check-costs }

The check runs before every model request, so its time adds to every step of a
run. The table gives the p95 time per check, measured with the
[`evals/stale_file_check`](https://github.com/vstorm-co/agenticos/tree/main/evals/stale_file_check)
harness: 5 series of 200 checks on an Apple M1 Pro laptop. Postgres and
sandboxd 0.3.0 ran in Docker Desktop's virtual machine on the same laptop, and
the sandboxd checks themselves raised the load average above 6. Read the times
as an upper estimate for such a setup. The p95 of separate series differed by
at most 25%, except 39% for one sandboxd file. The default does not depend on
that case.

The stored-project times come from a later run at a load average of 2.4-4.1.

| Tracked files | sandboxd project | Stored (`state`) project |
|---|---|---|
| 1 file of 4 KiB | 111 ms | 20 ms |
| 5 files of 4 KiB | 142 ms | 20 ms |
| 20 files of 4 KiB | 348 ms | 21 ms |
| 20 files of 4 KiB, one changed | 392 ms | 22 ms |
| 20 files of 50 KiB | 391 ms | 21 ms |
| 1 file of 4 KiB beside an untracked 50 MiB file | - | 21 ms |
| 1 file of 4 KiB beside 2000 untracked files of 1 KiB | - | 21 ms |

- On a sandboxd project, the time grows with the number of tracked files,
  because each file is a request to the sandbox service. A remote service adds
  its network round trip to each of them.
- On a stored project, the check is one database query for the digests of the
  tracked files. The query took under 1 ms in each case, and the size of the
  files does not change its time. The rest of the 20 ms goes to the database
  session and to the project access check before the query. Postgres reads the
  digests of all the project's files at once, about 90 bytes per file, so only
  a project with many thousands of files makes the query slower.

A deployment that turns the setting on accepts these times on every model
request. The default stays off until a check on 20 sandboxd files takes 50 ms
or less.

## Workflow runs { #workflow-runs }

Work done through an App in a task kept in the project - an
[App task](https://vstorm-co.github.io/agenticos/artifacts/#app-tasks) - is listed on **Workflow runs**, newest
activity first, with the App, who started the task and its status. Narrow it by
status, by workflow and by the days the task was active.

Open a task to see each of its runs with its workflow, status, who started it and
when, a retry marked as one, and the first line of an error.

A run whose results could
not be saved says why, and **Save again** saves them as whoever presses it, if they may
use the project. Below are the files
it was given, how many answers the page saved, and what the runs delivered, each
opened as the project's own file. **Open in** goes back to the App with the task
open. Its creator, or whoever may edit the project, can delete it: its history and
answers go, while the files in the project folder stay.

Only tasks kept in this project are listed: never a member's personal task, nor
work for another project that used the same App or workflow. Whoever may view the
project reads the tab.

## Graph view

In the file explorer, choose **Graph view** to browse linked Markdown notes.
The same view works for shared project files, sandbox workspaces and an approved
Desktop folder. Each location keeps its own graph; local notes are not uploaded.

The graph opens full screen with coloured points, thin links and labels that appear
when zooming in or selecting a note. Direction arrows and persistent labels are
optional. Floating controls provide search, file browsing, note details and zoom.
Groups colour notes by folder by default, or by their first tag. Hide individual
groups or filter a folder and its descendants; reset filters to show all notes.

The file browser uses the same folder tree and file icons as other workspaces.
Only indexed Markdown notes become graph nodes; other files open in the shared
viewer. Dragging points arranges this view without changing files or links.
Use the expand/collapse control or Escape for an inline canvas, or the back arrow
for the file explorer.

Use `[[notes/topic|label]]`, inline Markdown links such as
`[Topic](topic.md)`, or frontmatter relationships to connect notes:

```yaml
---
title: Agent memory
aliases: [Memory]
tags: [agents, research]
related: ["[[notes/retrieval]]"]
sources: [sources/report.md]
---
```

`links`, `related` and `sources` accept a string or a list of strings. External
URLs remain citations rather than nodes. Wiki links resolve by exact path or a
unique filename, title or alias; duplicate names remain unresolved. Markdown
links are relative to their note. Examples in code and HTML comments are ignored.

Search titles, paths, aliases or tags. Select a node to see its links, backlinks
and unresolved references, then **Open note** to read it. Shared project files
retain their existing **Edit file** control and permissions. Use the zoom controls
and drag empty canvas space to move around; the note list also works by keyboard.

The view rereads files every 30 seconds while open, on window focus or when you
choose **Refresh**. Agents only update notes and their links; they do not regenerate
HTML. Apps can already refresh table and workflow-log bindings, but have no
workspace-file binding; this graph reads the notes directly. A graph refresh does
not schedule an agent to verify facts or refresh sources.

A scan includes up to 200 Markdown files, 256 KiB per file and 8 MiB total, within
the source listing's own limits. Relationships are capped at 256 per note and 2048
across the graph; reaching either cap also marks the graph incomplete. Aliases
and tags share a budget of 128 entries per note and 4096 across the graph. The view identifies omitted or unreadable files,
invalid YAML and incomplete listings. A missing reference can mean a skipped note,
not just a broken link. Refresh is eventual; concurrent edits can span two scans.

## Local folders in the desktop app

The **Files** tab separates **Shared project files** from **This computer**. A folder approved during project creation opens automatically on this installation; otherwise Shared project files opens first. Select This computer to connect a folder. Once connected, **Folder settings** changes or disconnects it; its path and access mode stay visible without repeating the setup form.

Shared project files contains uploaded copies available to people with project access. To share a local file, select that source and upload a copy. These locations do not synchronize: editing a local file does not update an uploaded copy, and sharing project membership does not grant disk access. The **Shared project workspace** controls under Instructions change only server storage; they do not connect or disconnect a personal folder.

The native picker confirms the folder grant, initially read-only. This connection belongs to the current account and organization on this computer. Disconnecting it leaves native grants used by other chats intact. Local preview lists up to 500 entries, skips generated folders such as `.git` and `node_modules`, and shows read failures without silently switching to cloud files.

New desktop chats in the project inherit this folder and its approved access
mode. Project instructions still apply, while sandbox tools work locally rather
than in the shared container. Change **Work on** for an individual chat to override
that choice; existing conversations keep their own settings. The folder shortcut
beside the composer opens these controls. An unavailable computer or revoked grant
does not switch the run to Cloud. Phones and browsers continue to use shared
project files; the connection does not give them remote access to your computer.
Agent answers and tool results saved in a project chat remain visible to people
who can read that chat, so consider its audience before discussing private files.

## Sharing and permissions

A project is private to whoever created it until they share it, with the same
**Share** dialog an agent or a skill uses: people, [departments](https://vstorm-co.github.io/agenticos/departments/)
or the whole organization, each at a level.

| Grant level | Permission      | What it allows                                                 |
| ----------- | --------------- | -------------------------------------------------------------- |
| `read`      | `projects:view` | See the project, its files and its instructions                |
| `use`       | `projects:use`  | Chat in it; add, edit, rename, move and remove files           |
| `edit`      | `projects:edit` | Change its instructions and default agent, share it, delete it |

Roles hold these at the usual scopes: an Owner or Admin reaches every project, a
Builder works in and edits the ones shared with them, a Member edits their own
and works in shared ones, and a Viewer reads what was shared. A chat whose author
loses `projects:use` stops reaching the project's files on its next turn.

**A project's chats are its members'.** Whoever may see a project reads every
chat in it, and whoever may work in it (`use`) continues them: their turns carry
their own name and face, so a thread several people worked on says who asked
what. Renaming, archiving or deleting a chat stays with whoever started it. On
the **Chats** tab each row says whose the chat is, which agents answer in it, when
it last moved or who is at work in it right now, and who has had it open - the
latest faces, with every name on hover; whoever has it open right now comes
first, with a green dot. A chat
outside any project stays its author's own, as everywhere else in the console.

When you continue a chat in the console, the agent can use earlier tool arguments
and results from its transcript. It can reuse a tool that succeeded earlier if
that tool is still available. New calls use the current participant's access and
the current approval rules.

A project's chat is not shared on its own, by link or with a person: it is read
through the project, so share the project instead.

**Working in one chat together.** Several people can be in a project's chat at
once. A bar over the transcript shows who else has it open, and its owner can
invite somebody from there. While one of them writes, the others see their face and
"Anna is typing" over the composer. A question one of them asks, and the agent's answer,
appear for everybody in the chat as they are written. **Reply** on any message
quotes it above the composer, and the reply carries the quote - on screen, and to
the agent, which reads each person's turn under their name and is told the chat
may have several people in it, so it knows who asked what and what "yes, do that"
is about.

## Deleting a project

Deleting a project removes its container and every file in it. Its chats are
kept as ordinary chats, outside any project - except one whose starter's account
was deleted, which only the project still reached and which goes with it.

## Where projects show up

- **Projects** in the sidebar lists the three you used most recently, above the
  link to all of them. An unread-answer icon marks a project with a chat response you have not read.
- The chat list files every chat in the projects you can see - yours and your
  teammates' - under the project's name, above the chats outside any project.
- The dashboard's **Projects** card shows a row of them, with the chats in each.
- `GET /api/v1/projects` and its sub-routes are part of the public API, so a
  script can create a project and fill it with files. See [the API](api.md).


## Keep a project on track

Choose **Keep project on track** on a project's page. Select a published agent you can edit, review its resources and connected accounts, name the new agent and task table, choose a cadence, and explicitly approve **Publish and start**. This creates a private copy of that agent, a task table (private unless you choose organization visibility), saved All tasks, Board, Open tasks and Blocked views, and a routine pinned to the new version. The original agent is unchanged.

The routine runs as you inside that project and reports in its project conversation. It reads task state, verifies progress from the reviewed sources, updates next actions and flags blockers and deadlines. Sending an external follow-up still needs the usual authorization. New sources, account consent or a workspace replacement require a new access review. Losing project access stops subsequent tools; queued project notifications recheck the recipient's current project access. An identical setup retry reuses its existing resources. Manage its cadence and access review under Routines; open its table from the project page.

An ownerless scheduled conversation in a project can be renamed, archived or deleted by someone with permission to edit that project. Chats started by another person remain under that person’s management.


Deleting a project also erases its memory claims and derived shared copies, and attempts to remove its registered provider webhooks before cascading its routines. An unavailable provider is logged; it does not block deletion.


## Linked resources

The **Resources** tab groups existing agents, workflows, apps and tables without copying them. An empty tab suggests what you can link, by name: press **Add** beside an item, or **Browse everything** to select several, and optionally mark a linked workflow as the main workflow. A resource can belong to several projects. Search this list by name or description; the agent and workflow catalogs also offer a project filter. Project names are searchable from the command palette.

Links do not grant access: each resource keeps its own permissions, versions and schedules. Removing a link or deleting a project leaves the original resource intact. Deleting a resource removes its links. Marking a main workflow does not run it.

A project opens on **Chats** by default; an explicit tab link still opens that tab. Use the plus beside a recent project in the chat sidebar to start a new chat there. Read-only projects do not offer this action.

## Copy a project { #copy-a-project }

Previewing and importing a project bundle requires `projects:create`. The importer checks permissions separately for each linked resource you choose to create or reuse.

You can include links to resources you can view and select a linked workflow as the starting point. Changing those links or the starting point after import requires `projects:edit`. Restoring files and folders from a ZIP requires `projects:use` on the new project.

Open a project and select **Export**. Choose the linked definitions to include. For ZIP, select up to 500 files and folders. Select a folder such as `reports/` to preserve it even when empty. Select its files separately. The API accepts the same paths in `project_paths`. Review the content first. A file can contain private information.

In **Projects**, select **Import** and review each mapping. The copy is private and uses stored files. New agents and workflows remain drafts. Copy supported Apps and tables, link existing ones or skip them. Copied Apps open privately with actions and queries disabled until you review and restore the version with bindings. Sharing, credentials and run history stay with the original project.

With permission to view connections, you can map the source sandbox to a destination. The import keeps files in storage. Review the suggested sandbox after import, then confirm **Move project files** to transfer them. Check the runtime separately in project settings. API clients use the mapped ID from `reused` in a separate `POST /projects/{project_id}/workspace-move` request.

To roll back an agent or workflow, choose **Restore an existing draft** after importing. Select the private copy and the destination you can edit. Confirm its name to replace all unpublished changes. Anyone with draft access can see the result. Published versions, workflow settings and permissions stay unchanged. Review the remapped dependencies before publishing. API clients read the imported draft and send its graph to `PATCH /workflows/{id}/draft` or its spec with the destination name and description to `PUT /agents/{id}/draft`. Send the destination’s `expected_revision` in both cases. If another editor saved changes, review the new draft before trying again.

To export current published agent specifications and workflow graphs, select **Use published agents and workflows instead of drafts**. The project keeps its current settings. Publish the root agent or workflow first if you choose this option.

Table managers can copy standalone schemas to new private tables. Choose
**Table records** in ZIP for up to 10,000 live rows within the 4 MiB manifest
limit. Review the data before sharing. Automatic numbers allow schema copies
only. Map tables with links, people, agents, rich text, templates or automatic
fills to an existing table instead. Copies get new column and option IDs.
Check workflow bindings that rely on those IDs before publishing.
Cleared cells stay empty. If a record still uses an archived option,
replace it before exporting records or copy only the schema.

## Generate a shared workbook with a private skill { #private-skill-workbook }

The [workbook example](https://github.com/vstorm-co/agenticos/tree/main/examples/project-workbook)
contains an importable skill with instructions, a Python generator, references,
a test and a real binary XLSX template. Import `quote-builder` into the skill
library, keep it private, and bind its published version to an agent that users
may run. Use a Docker runtime with `openpyxl`, private conversation or run scope,
and live Project mounts. Leave the command target on **Automatic** or **Agent**.
The template, scripts, credentials and scratch files stay with the agent.

1. Share a project with the intended coworkers using a group or explicit grants.
   Start its chat and attach `Wejście/Żółć 📊.xlsx` there. The example input has
   numbers in A1/B1 and can retain formulas elsewhere. This upload is the shared
   input; no second upload into the agent workspace or transfer tool is needed.
2. Open **Tools & files**. Its status checks the selected agent's configuration
   and, on updated hosts, the gateway's verified transport without provisioning
   a sandbox or lease. An unavailable or unsupported command path names the
   operator action. Text chat and authorized project file tools remain available.
   Transport success does not promise binding authorization or mount health;
   every command and file operation still enforces those checks.
3. Ask the agent to use `quote-builder` and explicitly save
   `Wyniki/Oferta v1.xlsx`. The generator resolves both arguments under the
   server-provided `PROJECT_DIR`, uses its private template and writes a new file
   exclusively. It preserves the input and refuses an existing result path.
   Retrieve the exact result from the project's Files or the chat Files picker.
4. A second authorized member starts a separate chat in the same project and
   uses `Wyniki/Oferta v1.xlsx` as input, saving `Wyniki/Oferta v2.xlsx`. The optional
   final generator argument changes the formula factor, for example `3`. The
   first result stays intact. Project sharing never grants direct access to the
   agent owner's private skill library or another chat's scratch files.

For a gateway signed by an organizational CA, the deployment administrator must
use an updated sandboxd/exporter build supporting
`SANDBOXD_FILESYSTEM_CA_BUNDLE`. Mount a **public PEM CA bundle** read-only into
sandboxd and set that variable to its container path, for example
`/operator-ca/organization.pem`. The limit is 64 KiB; private keys are refused.
The broker extends public roots and passes the same extra roots only to its
private exporter. Hostname and expiry checks remain enabled. Enabling mounts or
rotating this bundle does not silently replace an existing private workspace:
start a new conversation or explicitly recreate its filesystem while preserving
its files. Never disable certificate verification.

The API client's HTTPS connection to sandboxd is a separate transport. If that
endpoint also uses organizational trust, configure its normal `SSL_CERT_FILE`
with a bundle containing **both public roots and organizational roots**. The
filesystem setting covers sandboxd-to-gateway and exporter-to-gateway trust.
Neither trust path is selectable by the model or a project member.

The **Project files live acceptance** CI job builds the exact reviewed sandboxd
source pinned in its workflow, without publishing a dependency release. It runs
real PostgreSQL, an HTTPS gateway and Linux NFS: imported private assets, Unicode
XLSX input, formulas, shared downloads, new versions, overwrite refusal and
revoked/expired access. This deterministic command proof does not claim that a
particular model selected the correct tool.
