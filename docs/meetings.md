# Meetings { #meetings }

An agent can send a bot to a Google Meet or Microsoft Teams call. The bot joins as
a visible participant, keeps a transcript, answers questions written to it in the
call's chat, and leaves a summary with the decisions and action items it heard.
Everything it keeps belongs to the member who sent it.

This page is about what a member sees and what an operator configures. The tools
an agent calls and their configuration are in the
[capability catalog](reference/capabilities.md#google-meet).

## Sending a bot { #sending-a-bot }

You need permission to run the selected agent, including the default AgenticOS
agent. If no default agent is installed, a transcription-only bot still requires
`agents:run`. Calendar sends check access again when the bot is due.

There are three ways to send one:

- **From a chat.** An agent with the _Meeting notetaker_ capability (`google_meet`)
  sends its bot when the member gives it a link.
- **From the console.** **Meetings → Send bot** takes a Google Meet or Teams link
  and the agent whose bot joins, and optionally the project the meeting goes to
  (`project_id`; without one, the project its series remembers). With no agent picked, it is the organization's
  AgenticOS agent; only published agents are offered. Before it is sent, the
  dialog says what would stop the bot (no sandboxd host, the organization's or the
  deployment's limit) and what it would miss (no worker serving the `meeting` pool,
  so it waits in the queue; no speech to text for a bot that records, with a link
  to set it up for the organization or for the agent). `GET /meetings/readiness`
  answers the same, and also how the bot joins.
- **From the calendar.** **Meetings → Calendar** lists the coming week's calls on
  the member's connected Google and Outlook calendars, with **Send bot** and
  **Skip** for each. With none connected, **Connect an account** connects a
  Google or Outlook calendar from the tab itself, asking only to read it. A rule sends a bot without being asked: to every call, to
  every call with three or more people, or only to the series the member follows.
  A moved call moves its bot, even past the days the rule looks ahead, and one its
  organizer cancelled gets no bot. A call the member declined gets none from the
  rule, but one they send still goes. A call the member skipped, on any of their
  calendars, is never joined by their rule, and changing the rule calls off at once
  the bots it no longer sends.

The calendars are the member's own [connected accounts](integrations.md), read
with their consent. An organization account is never used.

An administrator can connect one dedicated Google account under **Meetings → Google
Meet account**. The deployment needs a sign-in browser (`BROWSER_SIGN_IN_CDP_URL`)
and an approved sandbox host. Sign in with the bot's account, return to
`meet.google.com` and confirm that all Meet bots in the organization can use it. The
organization vault holds the login. Calendar authorization through OAuth or Bridge is
separate.

Meet bots use this account by default in the console, chat and calendar. To send a
guest, select **Join as → Guest** in **Send bot**, or request a guest in chat.
Without an account the bot joins as a guest. Teams always uses a guest. The host may
still need to admit the bot. If a bot cannot join, its owner can reopen the send form
with the link and project filled in and review the settings before sending another
bot.

Disconnecting removes the login. A queued bot cannot switch to another account or a
guest. A bot already in a call stays until it leaves. Reconnect if Google requires a
new sign-in.

## In the call { #in-the-call }

**It says what it is.** Meet shows the dedicated account's name. A guest uses the agent's name or `guest_name`. Once let in, it writes one notice in the call's chat: the call is
transcribed for the person who sent it, whether its audio is recorded and for how
long, and that it will not speak. A host who turned chat off gets no notice, and
the bot then leaves before it keeps anything.

**Its camera shows the agent.** The tile shows the agent's animated avatar and
what the bot is doing: waiting to be let in, listening, thinking or answering. No
real camera or microphone is used. `show_avatar` turns the camera off.

**It answers in the chat.** Anyone can ask a question by writing `@<bot name>`
in the call's chat. Everyone in the call sees the reply. The agent receives
recent captions and chat messages and answers without tools or personal accounts.
The member who sent the bot pays for each reply. Turn off `answer_in_chat` to
disable replies. The bot answers up to `MEETING_CHAT_QUESTIONS_MAX` questions
in order and saves each reply as it appeared in the chat.

**It leaves on its own.** The bot leaves when the call ends, when it is removed,
when the member calls it out, after its longest stay, two minutes after everyone
else has left, and after fifteen minutes in which nobody spoke.

## The transcript { #the-transcript }

The live transcript comes from the call's own captions, with the speaker each line
was said by. Where `record_audio` is on (the default), the bot also records the
call's audio, a minute at a time, and keeps it for `MEETING_AUDIO_RETENTION_DAYS`
days only to transcribe it:

- a minute recorded while the call showed no captions is transcribed at once by
  the [speech to text](models.md) of the agent or the organization; a minute the
  captions covered part of is left to the pass after the call, so nothing is
  written twice;
- after the call, the whole recording is transcribed once more into a second
  version. It becomes the one read only when the call had no captions at all;
  otherwise it waits beside the captions for the owner to choose. Its lines name a
  speaker only where the captions named one person throughout that minute. When
  it fails, cannot run, or hears nothing where the captions heard speech, the
  meeting's page says why, and the owner can **Transcribe again** while the
  recording is kept. Where the recording has gaps, the transcript made from it
  says for how long, and so does what the summary of it is told.

A transcription or summary whose job stopped for good is not run again from the
background jobs list: the meeting's page offers it again, **Transcribe again** or
another summary, so nothing is written twice.

Once nothing more is written into it, the owner can correct a line, say who a
speaker is (with an e-mail, which links them to that member; someone already listed
by that e-mail, such as an invitee, becomes that speaker), and choose which
version is read. A correction made after someone else's newer change is refused,
and what was typed stays to save again. **Changes** on the meeting's page lists
every correction with what it changed. A transcript is the platform's speech
recognition, so names and words can be wrong.

## Summaries and action items { #summaries }

When the transcript stops changing, the meeting assistant writes a summary, the
decisions taken and the action items it heard, each with the line it was said in.
It runs as the meeting's owner on the organization's model and budget, and its run
is in Activity. For a meeting in a series it also reads the previous meeting's
summary, with its items still open on the task board; those nobody added are
listed apart, as suggestions. A transcript too long for one summary keeps its start and its end.

A series is one member's recurring meeting. An occurrence of a recurring calendar
event is in that event's series from its first meeting, whatever link each
occurrence has, so a room shared by other events never joins them. Any other call
link becomes a series the second time the member sends a bot to it. The owner can
take a meeting out of its series (**Take out of series** under **Series** on its page, or
`leave_series` on `PATCH /meetings/{id}`): later
meetings no longer read it as the previous one, and it never joins a series again.

The summary read starts where the series left off. **Since the last meeting** lists
the action items of the series' previous summarized meeting as the task board has
them now: done, still open, changed there (its title, its assignee or its due
date), or suggested and never added, with a link to that meeting. The assistant
read the same for the summary, and the list comes with the summary read
(`since_last` on `GET /meetings/{id}/summary`). A meeting matched to the series by
mistake is taken out on its own page, and the next one no longer follows it up.

The first summary tells its owner it is ready and keeps its decisions in the
project's memory, or in the sending agent's memory of its owner. Its action items
are proposals: the owner adds them to a task board with a button, one at a time or
the clear ones at once. Nothing is posted in a chat.

The assistant follows instructions for the project, then the series, then the
meeting. Set the series and project instructions through
`PUT /meetings/series/{id}/assistant` and `PUT /meetings/projects/{id}/assistant`.

You can enter instructions for a new meeting in **Send bot**. Retrying the
request or sending a bot to a call your bot is already attending leaves the
existing instructions unchanged. To change them, choose **Add instructions** or
**Instructions for the assistant** above the summary. You can also see which instructions the meeting
inherits from its project and series.

The first summary keeps nothing in memory, and says why on the meeting's page, when
the transcription of the recording failed or could not run, or when the meeting's
project, instructions, attachments or transcript changed while it was written. It
is still ready to read, and its owner adds its items by hand.

At the foot of the first summary, the meeting's page says what it did on its own:
the notification and memory, each delivered or skipped with the reason, and a
failed one with its error. One refusing does not stop the other. The owner can try a failed one
again (**Try again**, or `POST /meetings/{id}/summaries/{number}/redeliver`): only
that one is tried, the assistant does not run again, and nothing already
delivered is sent twice.

On the meeting's page the owner edits the summary read (its text and its decisions),
asks for another one, corrects an action item's title, owner or due
day, and adds action items to a task board or dismisses them. Only the first summary becomes the one read by itself: a later one
waits beside it, and the owner can compare the two before choosing it. A summary
that failed is shown with its reason, even when it was the first.

**Compare** sets a later summary beside the one read before the owner chooses it
(`GET /meetings/{id}/summaries/{number}/comparison`): the transcript lines that the
versions they were written from word differently, such as a person's correction or
the pass over the recording; the decisions one has and the other lacks; and the
action items heard differently, with the title, assignee or due day that changed.
Each decision and item links to the line it was said in. An item that is already a
board task shows the task as the board has it, because choosing either summary
leaves that task as people left it.

Each action item
links to the line it was said in, in the transcript version its summary read, and
so does the task it becomes. A day an item is due is that day on the task board,
wherever its owner is. When another summary of the meeting hears an item that is
already on the board, and the assistant says it is the same action, it links to
that task instead of adding a second one.

## The Meetings page { #the-meetings-page }

**Meetings** lists the calls the member's bots attended, and the ones shared with
them. A meeting's page is one column. Under its title are the platform, when the
call was and the faces of the people known to have been in it, then its project and
series beside the tabs.

Open **Summary** for the action items, **Transcript** for what people said and
**Chat** for the agent's replies. **Files** holds the owner's notes. **History**
lists the bot's settings and every correction. While the bot is in the call the page
opens on the transcript, and a link to a line opens the transcript on it. A calendar
invitee nobody heard is marked **Invited**, and the Meeting assistant is told they
are not known to have come. Choose **More actions → Leave call** to call the bot
out.

A meeting is its owner's. Only they correct, share or annotate it. Others read it
when the owner shares it with them, or when it is in a project they can see. Under
the title, **Project** puts the meeting in a project, or accepts the one the
assistant proposes, and can keep that project for the series' later meetings.

**Share** lets the owner pick a member, choose a recognized participant or revoke
direct read access. Copying the link grants no access. Project access is
independent.

Only the owner sees the link to join the call. Sharing the meeting or its
project gives readers access to the record without handing them a reusable
Google Meet or Teams link.

Notes for the assistant go under **Files**. Files and earlier meetings are attached
through the API. The **Upcoming meetings** dashboard widget shows the next calls and
which of them get a bot.

**Ask an agent** opens a private chat for whoever reads the meeting, answered by
the agent whose bot was in the call. Its first turn hands the agent the summary,
the call's chat and the transcript, as data to read rather than instructions, and
tells the reader when they were taken, from which transcript version and how many
of its lines; a long transcript keeps its start and its end. The chat is not
updated as the meeting goes on: each click opens a new chat with what is recorded
then, and deleting the meeting later leaves the chats opened from it.

## Deleting and keeping { #deleting }

**Delete** on a meeting's page lets its owner delete, for good:

- the **recording**, while the transcript made from it stays;
- the **transcript and chat**: every version, the call's chat and their corrections;
- the **summaries and action items**, and the decisions they kept in memory;
- the **participants and attachments**, with title and project changes and who
  each speaker was;
- or **everything**, which deletes the meeting itself.

A deleted part stays deleted: a transcription or a summary still running when it
goes writes nothing back. Tasks already added to a task board stay there, and so
do notifications already sent. The bot has to have left the call
first. A part made again after it was deleted, such as a summary asked for or a
person added, can be deleted again.

Before it deletes, the dialog lists what stays elsewhere: tasks on a task board,
a chat opened with **Ask an agent** and what
it was given, notifications already sent, the calendar entry and a followed
series with the call's title, and the deployment's backups until they expire.

The rows go at once; the recording's files go from file storage after that. The
dialog, then the meeting's page or the Meetings list, says whether they are
still being removed, gone, or failed to go, with **Try again**: until then the
files are still stored. `GET /meetings/file-removals` lists the removals that
have not finished.

The recording is deleted on its own after `MEETING_AUDIO_RETENTION_DAYS`. An
administrator can set a [retention period](governance.md#retention) for meetings:
a meeting that ended longer ago is then deleted whole. A
[personal data export](data-protection.md) holds every meeting a person sent a bot
to, with its transcript, summaries, chat, participants and their calendar rules.
Each summary in it names the transcript version it was written from, whose lines
the export carries, and the summary an edit copied; an action item heard as a task
an earlier summary added names that summary.

## For operators { #for-operators }

The bot runs in the [sandbox browser](sandbox.md) on the organization's default
sandbox connection, which must be a sandboxd host.

| Setting | Default | Does |
|---|---|---|
| `MEETINGS_MAX_ACTIVE_PER_ORG` | `3` | Bots one organization has in calls at once |
| `MEETINGS_MAX_ACTIVE` | `4` | Bots the deployment has in calls at once |
| `MEETING_BOT_MAX_MINUTES` | `480` | The longest stay, whatever an agent asks for |
| `MEETING_AUDIO_RETENTION_DAYS` | `7` | How long a recording is kept |
| `MEETING_CHAT_QUESTIONS_MAX` | `20` | Questions one meeting answers in its chat |
| `WORKER_MEETING_CONCURRENCY` | `4` | Bots one worker attends at once; keep it at least `MEETINGS_MAX_ACTIVE` across the workers |

Limits:

- The sandbox browser blocks UDP, so the call must fall back to TCP media.
- sandboxd ends a browser at `SANDBOXD_INTERACTIVE_MAX_LIFETIME`. The shipped
  compose files set nine hours; a host that keeps one hour makes the bot leave
  before then, and its meeting says why.
- The bot reads the platforms' English web interface. A redesign shows first as a
  bot that never gets in or an empty transcript.
- The Teams join, the recorder and the camera have not been tested against a live
  call yet.
