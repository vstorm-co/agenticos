# Meeting notetaker

Meeting bots (#2093). The capability has five tools. `meet_join` sends a visible
bot that never speaks into a Google Meet or Microsoft Teams call. `meet_status` reports where
the bot is. `meet_transcript` reads the transcript: the call's live captions and, where
the call shows none, speech to text on the recorded audio. `meet_leave` calls the
bot back. `meet_delete` deletes a meeting the bot has left, with everything kept about
it; one statement refuses a row whose bot is still joining, waiting or in the call, so
a bot never writes into a deleted meeting. The bot never speaks and never shares its
screen. It writes the transcription notice in the chat when it is let in, and, with
`answer_in_chat`, the agent's answers to questions that mention it (`chat.py`). Its
camera shows the agent's animated avatar and status (`_camera.py`). Hermes' `meet_say`
and realtime voice are not ported.

Beyond the tools, the same domain holds the meeting assistant's summaries and action
items (`summaries.py`, `assistant.py`), the calendar rule that sends bots on its own
(`calendar.py`), the console's records - corrections, shares, attachments - and
selective deletion (`records.py`, `service.py`). What a member sees is in
`docs/meetings.md`.

## Layout

| File | Holds |
|---|---|
| `_toolset.py` | `GoogleMeetTools`: the five tools, their prompts, and the member checks every one makes |
| `_capability.py` | The `GoogleMeet` dataclass and its instructions |
| `__init__.py` | The registry entry. `GoogleMeetConfig` is in `app/schemas/meeting.py` |

The domain is `app/services/meetings/`:

- `service.py`: what a tool may do. It records the meeting and queues its job.
- `runner.py`: the `run-meeting-bot` job and the `reap-meetings` sweep.
- `_bot.py`: `MeetingBot`, the loop every platform shares: admission, the chat notice, captions,
  the reasons to leave, and `CaptionBuffer`. A platform sets its selectors and scripts as class
  attributes and implements the join, mute and captions steps.
- `google_meet.py`: `GoogleMeetBot`, the Meet join flow, captions panel and caption language.
- `teams.py`: `TeamsBot`, the Teams join on the web as a guest, and `teams_url`.
- `_audio.py`: the in-page recorder and the parsing of the minutes it hands over.
- `transcripts.py`: stored minutes, the live and final transcriptions, and the audio's expiry.
- `chat.py`: questions asked in the call's chat and the agent's answers.
- `_camera.py`: the canvas the bot's camera shows.
- `summaries.py`, `assistant.py`: the meeting assistant and what members do with its summaries.
- `calendar.py`: the calendar rule, the `meeting-calendars` sweep that rereads calendars and
  the `meeting-calendar-bots` sweep that sends the bots due.
- `records.py`: corrections, shares and attachments in the console.

The id `google_meet` and the `meet_*` tool names predate Teams and are kept, so
published specs keep loading.
- `_browser.py`: the sandbox browser and the DevTools tab that the bot drives.

## How it attends

1. `meet_join` checks the link, the organization's and the deployment's limits of
   bots in calls (`MEETINGS_MAX_ACTIVE_PER_ORG`, `MEETINGS_MAX_ACTIVE`) and the
   default sandbox connection. One advisory lock admits sends one at a time. It
   then writes a `meetings` row and queues `run-meeting-bot` in the same
   transaction.
2. The job runs on the `meeting` pool, so a bot never holds a slot an agent run
   needs. It checks again that the member is active, then
   opens a sandboxd `browser` session named `meeting-<id>`. Meet is told that there
   is no camera and no microphone. A meeting sent from a run that acts for the
   member privately (`RunAudience.browses_signed_in`, and never a project chat or
   a chat shared to edit) is marked `signed_in`; its browser starts with the
   Google cookies of the member's kept sign-ins
   (`browser_sign_in.load_for(..., site="google.com")`). The cookies go only to a
   sandbox host the deployment runs, its own sandboxd or a host in
   `BROWSER_CDP_ALLOWED_HOSTS`, as `browser_use` does; on any other connection
   the bot is a guest. Meet's session is issued
   from accounts.google.com, so every `*.google.com` cookie is taken, never the
   sign-in's `localStorage`. The stay is cut to a minute less than the
   browser lifetime sandboxd publishes in its policy. sandboxd renews a browser's
   idle on input only, so a tab that has only read for a minute moves the mouse.
3. The bot opens the link with `hl=en`, because every probe reads Meet's English UI.
   It presses *Continue as guest* when Meet offers it, types the guest name and
   presses *Join now*, *Ask to join* or *Join here too*; a signed-in bot gets no
   name field. A name field shown to a signed-in bot means Google no longer
   accepts the sign-in, and the bot is a guest: `joined_as_account` records which
   it was when it is let in, so the agent never claims the account on a hope. A join button still on the page a second after the press was
   missed, and is pressed again. *Join here too* may sit behind *Other ways to
   join* when the member is in the call on the same account. It never presses
   *Switch here*, which would move the call off the member's own device.
4. While the guest waits to be let in, the row is `waiting`. When the bot is
   admitted, it writes a notice in the call's chat: the call is transcribed for
   the member who sent it, from the captions and, when the agent's `record_audio`
   is on (the default), a recording of its audio kept for
   `MEETING_AUDIO_RETENTION_DAYS` days only to transcribe it; the bot will not
   speak. Without `record_audio` the notice says no audio is recorded. #2093 asks for a visible bot and a text notice, and a signed-in bot
   shows the member's name, not `guest_name`. `chat_notice_sent` is true only
   once the chat shows the message; a host who turned chat off leaves it false.
   The bot then leaves before captions are on and keeps nothing it heard
   (`no_chat_notice`, status `failed`): neither the member's name nor a guest
   name the agent chose need tell the call a bot is listening. Otherwise the bot
   closes the chat
   panel, turns captions on and optionally sets the caption language. Meet
   keeps the captions toggle in its *Captions and translation* panel, so the bot
   opens the panel and presses *Turn on captions*; captions are on once that
   toolbar button reads pressed. A
   `MutationObserver` then reports caption rows. `CaptionBuffer` merges Meet's
   growing and corrected partial captions into settled lines.
5. Every few seconds the bot writes the settled lines and its heartbeat, and reads
   `stop_requested_at`, which `meet_leave` sets. Every minute it checks that its
   member is still active. If Meet turns captions off, the bot turns them on again.
   A recording bot starts its recorder only once the notice is in the chat. The
   tab was given `_audio.CAPTURE_JS` before its first document; it remembers
   every remote audio track the page's peer connections receive, mixes them in
   an `AudioContext` and records them with `MediaRecorder` as WebM/Opus at
   32 kbit/s, one whole file a minute. The bot drains finished minutes at each
   beat and takes the last one as it leaves. Each goes to file storage under
   `meetings/<org>/<meeting>/audio/` and to `meeting_audio_segments`. A minute
   recorded while the call showed no captions is queued as
   `transcribe-meeting-audio` (the `system` pool) and heard by the speech to
   text of the meeting's agent, or the organization's once the agent is gone,
   into the live transcript, with no speaker. Every transcription leaves a usage
   row with the surface `meeting`, attributed to the member.
6. The bot leaves for one of these reasons:
   - a leave request
   - the longest stay ends
   - the waiting-room timeout ends, or the longest stay ends before anyone lets
     the bot in (`lobby_timeout`)
   - the host denies or removes the guest
   - the call ends
   - the guest is the only one left for two minutes: Meet no longer says "You're
     the only one here", so the bot also reads the count on Meet's *People* button
   - nobody has spoken for fifteen minutes once captions are on (`silent`). Meet
     counts other notetakers as people, and they never speak, so a call left to
     them ends this way
   - the page is lost, or shows neither the call nor a known ending for a minute
     (`page_closed`)

   It presses *Leave call*, and the sandbox session is destroyed.

When the bot has left, the live transcript (version 1 in
`meeting_transcript_versions`) is closed and, if minutes were recorded,
`transcribe-meeting` is queued on the `agent` pool, never the `meeting` pool,
whose slots stay free for bots joining calls. It hears every minute once more
into version 2, naming a speaker only where the captions named one person alone
in that minute. Version 2 becomes the one
`meet_transcript` reads (`current_version`) only where the live version holds no
captions at all; beside captions it stays for a person to choose, because it
names fewer speakers. A minute that fails stops the pass (`final_status`
`failed`, with the reason) and the live transcript stays. `purge-meeting-audio`
deletes the audio hourly once `audio_expires_at` passes. Deleting a meeting, or its
recording alone, queues a `cleanup-external-state` job for its audio prefix in the
same transaction. A part the owner deleted carries a `*_erased_at` marker, and a final
pass or summary that ends after it writes nothing back.

`reap-meetings` closes a row whose heartbeat is more than five minutes old as
`reaped`, and destroys its sandbox session. It leaves a row whose job is still
queued for up to fifteen minutes, and it closes with a conditional update, so a
bot that beats in the meantime keeps its row.

Only a run that is the member alone in a private chat, direct message or schedule
reads any of their meetings. Any other run, including an API key or an event
trigger, reads only a meeting sent from its own conversation, and a `meet_join`
there that finds the member's bot already in the call says only that. Such a run
with no conversation sends no bot at all: nothing could read it back or stop it. The transcript reaches the model
fenced as data.

## Limits to know

- The sandbox Chromium blocks UDP, so Meet must fall back to TCP media. If a
  deployment's network blocks that too, the guest never connects.
- sandboxd clamps a browser's lifetime to `SANDBOXD_INTERACTIVE_MAX_LIFETIME`.
  Its own default is one hour; the shipped compose files set nine, which covers
  the longest stay (`MEETING_BOT_MAX_MINUTES`, 480) with its waiting room. Agent
  browsers ask for an hour themselves, so the higher ceiling changes only bots.
  On a sandbox host that keeps one hour the bot leaves before then and says why.
- Meet's selectors and English labels are what the probes read. A Meet redesign
  shows up first as `lobby_timeout` or as an empty transcript.
- Google refuses most automated guests, so the bot is reliable only signed in to
  the member's account. A guest that Google turns away ends `denied`, and its
  error says how to send it signed in.
- Teams: the bot is a guest and never signs in. An organizer's tenant that turns
  off anonymous join refuses it (`denied`). It presses only a leave button, never
  *End meeting*. The caption language is the meeting's, set for everyone by whoever
  turned captions on, so `caption_language` is not applied. Teams' web UI has not
  been tested against a live call yet.
- The recorder has not been tested against a live call. It needs the sandbox
  Chromium to decode remote WebRTC audio and run an `AudioContext` without a sound
  card; where it cannot, no minute is recorded and the final pass is
  `unavailable`.
- The speech to text here hears a minute at a time and returns no timestamps or
  speakers, so it cannot say who spoke when several people did in one minute.
- Each bot holds one slot of the `meeting` worker pool while it is in the call
  (`WORKER_MEETING_CONCURRENCY` per worker), so keep `MEETINGS_MAX_ACTIVE` at or
  below that times the workers serving `meeting`, or admitted bots wait queued.

## Origin

The join flow, probes, caption observer and leave conditions are ported from the
Hermes Agent `google-meet` plugin (MIT licence, Nous Research), from Playwright to
DevTools input over the sandbox browser. The Teams caption, toolbar and leave
selectors are ported from Live-Captions-Saver (MIT licence, Denis Molodtsov),
whose notice is in `teams.py`'s docstring. See `docs/licenses.md`.
